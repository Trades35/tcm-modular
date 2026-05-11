"""
Publisher UI — upload interface with queue manager, AI controls, quota display.
"""

import os
import subprocess
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.config import get_config
from core.events import emit
from .worker import PublisherWorker


class PublisherWidget(QWidget):
    """Publisher tab for uploading images to a Tumblr blog."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self.worker = None
        self._requests_today = 0
        self._requests_this_minute = 0
        self._daily_limit = 20
        self._minute_limit = 5
        self._quota_reset_timer = None
        self._setup_ui()
        self._load_blog_list()

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # ── Left: Controls ──────────────────────────────────────
        left = QWidget()
        left.setMaximumWidth(340)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)

        # Blog selector
        blog_group = QGroupBox("Target Blog")
        blog_form = QFormLayout(blog_group)
        self.blog_combo = QComboBox()
        self.blog_combo.setMinimumWidth(180)
        blog_form.addRow("Upload to:", self.blog_combo)
        left_layout.addWidget(blog_group)

        # Post state
        state_group = QGroupBox("Post Options")
        state_form = QFormLayout(state_group)
        self.state_combo = QComboBox()
        self.state_combo.addItem("Queue (let Tumblr schedule)", "queue")
        self.state_combo.addItem("Draft (save as draft)", "draft")
        self.state_combo.addItem("Published (post immediately)", "published")
        state_form.addRow("Post as:", self.state_combo)
        left_layout.addWidget(state_group)

        # Queue folder
        path_group = QGroupBox("Queue Folder")
        path_layout = QVBoxLayout(path_group)
        path_row = QHBoxLayout()
        self.queue_path_label = QLabel(self.cfg.queue_dir)
        self.queue_path_label.setWordWrap(True)
        self.queue_path_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        path_row.addWidget(self.queue_path_label, stretch=1)
        browse_btn = QPushButton("...")
        browse_btn.setFixedWidth(40)
        browse_btn.clicked.connect(self._browse_queue)
        path_row.addWidget(browse_btn)
        path_layout.addLayout(path_row)
        self.open_folder_btn = QPushButton("📂 Open Queue Folder")
        self.open_folder_btn.clicked.connect(self._open_queue_folder)
        path_layout.addWidget(self.open_folder_btn)
        left_layout.addWidget(path_group)

        # Queue Status
        status_group = QGroupBox("Queue Status")
        status_layout = QFormLayout(status_group)
        self.queued_label = QLabel("0")
        self.uploaded_label = QLabel("0")
        self.skipped_label = QLabel("0")
        status_layout.addRow("Queued:", self.queued_label)
        status_layout.addRow("Uploaded:", self.uploaded_label)
        status_layout.addRow("Skipped:", self.skipped_label)
        left_layout.addWidget(status_group)

        # Caption
        caption_group = QGroupBox("Caption")
        caption_layout = QVBoxLayout(caption_group)
        self.caption_input = QPlainTextEdit()
        self.caption_input.setPlaceholderText("Optional caption for all uploads...\nLeave empty to use AI captions if enabled.")
        self.caption_input.setMaximumHeight(80)
        caption_layout.addWidget(self.caption_input)
        left_layout.addWidget(caption_group)

        # AI Caption controls
        ai_group = QGroupBox("AI Captions (Gemini)")
        ai_layout = QVBoxLayout(ai_group)
        self.ai_enabled_cb = QCheckBox("Use AI-generated captions")
        self.ai_enabled_cb.setChecked(self.cfg.ai_enabled)
        ai_layout.addWidget(self.ai_enabled_cb)
        self.ai_status_label = QLabel("● Ready" if self.cfg.has_gemini_key else "● Not configured")
        self.ai_status_label.setStyleSheet(f"color: {'#a6e3a1' if self.cfg.has_gemini_key else '#f38ba8'}; font-size: 12px;")
        ai_layout.addWidget(self.ai_status_label)
        self.ai_quota_label = QLabel("Quota: 0/20 today  •  0/5 per min")
        self.ai_quota_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        ai_layout.addWidget(self.ai_quota_label)
        ai_hint = QLabel("Configure API key in ⚙️ Settings tab")
        ai_hint.setStyleSheet("color: #6c7086; font-size: 11px;")
        ai_layout.addWidget(ai_hint)
        left_layout.addWidget(ai_group)

        # Action buttons
        actions_group = QGroupBox("Actions")
        actions_layout = QVBoxLayout(actions_group)
        self.scan_btn = QPushButton("🔍 Scan for New Files")
        self.scan_btn.clicked.connect(self._on_scan)
        actions_layout.addWidget(self.scan_btn)
        self.upload_btn = QPushButton("📤 Upload All Queued")
        self.upload_btn.setObjectName("primaryButton")
        self.upload_btn.clicked.connect(self._on_upload)
        actions_layout.addWidget(self.upload_btn)
        self.stop_btn = QPushButton("⏹ Stop")
        self.stop_btn.setObjectName("dangerButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop)
        actions_layout.addWidget(self.stop_btn)
        self.clear_queue_btn = QPushButton("🗑 Clear Queue")
        self.clear_queue_btn.clicked.connect(self._on_clear_queue)
        actions_layout.addWidget(self.clear_queue_btn)
        left_layout.addWidget(actions_group)
        left_layout.addStretch()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(left)
        scroll.setStyleSheet("QScrollArea { border: none; }")
        layout.addWidget(scroll, stretch=0)

        # ── Right: Log ──────────────────────────────────────────
        right = QVBoxLayout()
        right.setSpacing(8)
        self.log_edit = QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        self.log_edit.setMaximumBlockCount(5000)
        right.addWidget(self.log_edit, stretch=1)
        layout.addLayout(right, stretch=1)

    # ═══════════════════════════════════════════════════════════════
    # HELPERS
    # ═══════════════════════════════════════════════════════════════

    def _append_log(self, level: str, message: str):
        from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
        colors = {"INFO": QColor("#a6e3a1"), "WARNING": QColor("#f9e2af"), "ERROR": QColor("#f38ba8")}
        color = colors.get(level, QColor("#cdd6f4"))
        fmt = QTextCharFormat()
        fmt.setForeground(color)
        cursor = self.log_edit.textCursor()
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(f"[{level:7s}] {message}\n", fmt)
        self.log_edit.ensureCursorVisible()

    def _load_blog_list(self):
        self.blog_combo.clear()
        for p in self.cfg.profiles:
            name = p.get("name", "")
            if name:
                self.blog_combo.addItem(name)
        if self.blog_combo.count() == 0:
            self.blog_combo.addItem("thedistancewithin")

    def _browse_queue(self):
        directory = QFileDialog.getExistingDirectory(self, "Select Queue Folder", ".")
        if directory:
            pub = self.cfg.publisher_settings
            pub["queue_dir"] = directory
            self.cfg.publisher_settings = pub
            self.cfg.save()
            self.queue_path_label.setText(directory)

    def _open_queue_folder(self):
        path = self.cfg.queue_dir
        if os.path.exists(path):
            system = __import__("platform").system()
            if system == "Darwin":
                subprocess.Popen(["open", path])
            elif system == "Windows":
                os.startfile(path)
            else:
                subprocess.Popen(["xdg-open", path])

    def _validate_folders(self) -> bool:
        pub = self.cfg.publisher_settings
        queue = Path(pub.get("queue_dir", "queue")).resolve()
        uploaded = Path(pub.get("uploaded_dir", "uploaded")).resolve()
        if queue == uploaded:
            QMessageBox.warning(self, "Invalid Configuration", "Queue and Uploaded folders cannot be the same.")
            return False
        return True

    # ═══════════════════════════════════════════════════════════════
    # GEMINI QUOTA
    # ═══════════════════════════════════════════════════════════════

    def _get_seconds_until_quota_reset(self):
        try:
            from datetime import datetime, timedelta
            import pytz
            pacific = pytz.timezone("America/Los_Angeles")
            now = datetime.now(pacific)
            reset = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
            return int((reset - now).total_seconds())
        except Exception:
            return 86400

    def _start_quota_reset_timer(self):
        seconds = self._get_seconds_until_quota_reset()
        self._quota_reset_timer = QTimer(self)
        self._quota_reset_timer.setSingleShot(True)
        self._quota_reset_timer.timeout.connect(self._on_quota_reset)
        self._quota_reset_timer.start(seconds * 1000)

    def _on_quota_reset(self):
        self._requests_today = 0
        self._requests_this_minute = 0
        self._update_quota_display()
        self.ai_status_label.setText("● Ready (quota reset)")
        self.ai_status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")
        self._start_quota_reset_timer()

    def _check_gemini_status(self):
        if self.cfg.has_gemini_key and self.cfg.ai_enabled:
            self.ai_status_label.setText("● Ready")
            self.ai_status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")
            if not self._quota_reset_timer:
                self._start_quota_reset_timer()
        else:
            self.ai_status_label.setText("● Not configured")
            self.ai_status_label.setStyleSheet("color: #f38ba8; font-size: 12px;")

    def _update_quota_display(self):
        seconds = self._get_seconds_until_quota_reset()
        hours = seconds // 3600
        minutes = (seconds % 3600) // 60
        self.ai_quota_label.setText(
            f"Quota: {self._requests_today}/{self._daily_limit} today  •  "
            f"{self._requests_this_minute}/{self._minute_limit} per min  •  "
            f"Resets in {hours}h {minutes:02d}m"
        )

    def _increment_request_count(self):
        self._requests_today += 1
        self._requests_this_minute += 1
        self._update_quota_display()
        QTimer.singleShot(60000, lambda: self._reset_minute_count())
        if self._requests_today >= self._daily_limit:
            self.ai_status_label.setText("● Daily limit reached")
            self.ai_status_label.setStyleSheet("color: #f38ba8;")

    def _reset_minute_count(self):
        self._requests_this_minute = 0
        self._update_quota_display()

    # ═══════════════════════════════════════════════════════════════
    # ACTIONS
    # ═══════════════════════════════════════════════════════════════

    def _on_scan(self):
        blog = self.blog_combo.currentText()
        if not blog:
            QMessageBox.warning(self, "Missing Blog", "Select a target blog.")
            return
        if not self._validate_folders():
            return

        self._set_running(True)
        self.log_edit.clear()
        self._check_gemini_status()

        self.worker = PublisherWorker(blog_name=blog)
        self.worker.set_scan()
        self.worker.log_message.connect(self._append_log)
        self.worker.status_update.connect(self._update_status)
        self.worker.scan_complete.connect(lambda _: self._set_running(False))
        self.worker.error_occurred.connect(lambda msg: QMessageBox.critical(self, "Error", msg))
        self.worker.start()

    def _on_upload(self):
        blog = self.blog_combo.currentText()
        if not blog:
            QMessageBox.warning(self, "Missing Blog", "Select a target blog.")
            return
        if not self._validate_folders():
            return

        state = self.state_combo.currentData()
        caption = self.caption_input.toPlainText().strip() or None

        ai = self.cfg.ai_settings
        ai["enabled"] = self.ai_enabled_cb.isChecked()
        pub = self.cfg.publisher_settings
        pub["ai_captions"] = ai
        self.cfg.publisher_settings = pub
        self.cfg.save()

        self._set_running(True)
        self.log_edit.clear()
        self._check_gemini_status()

        self.worker = PublisherWorker(blog_name=blog)
        self.worker.set_upload_all(state=state, caption=caption)
        self.worker.log_message.connect(self._append_log)
        self.worker.progress_update.connect(lambda cur, tot: self._append_log("INFO", f"Progress: {cur}/{tot}"))
        self.worker.upload_complete.connect(lambda count: self._append_log("INFO", f"✅ Upload complete: {count} file(s)"))
        self.worker.caption_generated.connect(self._increment_request_count)
        self.worker.status_update.connect(self._update_status)
        self.worker.upload_complete.connect(lambda _: self._set_running(False))
        self.worker.error_occurred.connect(lambda msg: QMessageBox.critical(self, "Error", msg))
        self.worker.start()

    def _on_stop(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()

    def _on_clear_queue(self):
        reply = QMessageBox.question(self, "Clear Queue", "Remove all queued files?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply == QMessageBox.Yes:
            from core.database import Database
            db = Database(Path(self.cfg.queue_dir).parent / "publisher.db")
            db.clear_queue()
            db.close()
            self.queued_label.setText("0")
            self._append_log("INFO", "Queue cleared.")

    def _update_status(self, status: dict):
        self.queued_label.setText(str(status.get("queued", 0)))
        self.uploaded_label.setText(str(status.get("uploaded", 0)))
        self.skipped_label.setText(str(status.get("skipped", 0)))

    def _set_running(self, running: bool):
        self.scan_btn.setEnabled(not running)
        self.upload_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.clear_queue_btn.setEnabled(not running)

    def showEvent(self, event):
        super().showEvent(event)
        self._load_blog_list()
        self._check_gemini_status()