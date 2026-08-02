"""
Publisher UI — container with sub-module tabs.
Controls panel on the left, QTabWidget on the right.
Sub-modules register tabs via add_sub_tab().
"""

import importlib
import os
import pkgutil
import subprocess
import platform
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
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
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.config import get_config
from core.events import emit
from .worker import PublisherWorker
from .database import PublisherDatabase


class PublisherWidget(QWidget):
    """Publisher container — hosts sub-module tabs."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self.worker = None
        self._sub_tabs = []

        # Gemini quota tracking
        self._requests_today = 0
        self._requests_this_minute = 0
        self._daily_limit = 20
        self._minute_limit = 5
        self._quota_reset_timer = None

        self._setup_ui()
        self._load_blog_list()
        self._load_sub_modules()

    def _setup_ui(self):
        """Build the complete Publisher UI."""
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # ── Left: Controls panel ─────────────────────────────────
        left = self._build_controls_panel()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(left)
        scroll.setMinimumWidth(100)
        scroll.setStyleSheet("QScrollArea { border: none; }")
        layout.addWidget(scroll, stretch=0)

        # ── Right: Tabbed sub-modules ────────────────────────────
        self.tab_widget = QTabWidget()
        self.tab_widget.setDocumentMode(True)
        layout.addWidget(self.tab_widget, stretch=1)

    def _build_controls_panel(self) -> QWidget:
        """Build the left controls panel."""
        left = QWidget()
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

        # NPF toggle
        npf_group = QGroupBox("Post Format")
        npf_layout = QVBoxLayout(npf_group)
        self.npf_cb = QCheckBox("Use NPF format (recommended)")
        self.npf_cb.setToolTip(
            "NPF supports mixed media (text + images + video).\n"
            "Legacy format is image-only but faster."
        )
        self.npf_cb.setChecked(True)
        npf_layout.addWidget(self.npf_cb)
        left_layout.addWidget(npf_group)

        # Queue folder
        path_group = QGroupBox("Queue Folder")
        path_layout = QVBoxLayout(path_group)
        path_row = QHBoxLayout()
        self.queue_path_label = QLabel(self._get_queue_path())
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
        caption_group = QGroupBox("Caption (all files)")
        caption_layout = QVBoxLayout(caption_group)
        self.caption_input = QPlainTextEdit()
        self.caption_input.setPlaceholderText(
            "Optional caption for all uploads...\n"
            "Leave empty to use AI captions if enabled."
        )
        self.caption_input.setMaximumHeight(80)
        caption_layout.addWidget(self.caption_input)
        left_layout.addWidget(caption_group)

        # AI Caption controls
        ai_group = QGroupBox("AI Captions (Gemini)")
        ai_layout = QVBoxLayout(ai_group)
        self.ai_enabled_cb = QCheckBox("Use AI-generated captions")
        self.ai_enabled_cb.setChecked(self.cfg.ai_enabled)
        self.ai_enabled_cb.stateChanged.connect(self._on_ai_toggle)
        ai_layout.addWidget(self.ai_enabled_cb)

        self.ai_status_label = QLabel(
            "● Ready" if self.cfg.has_gemini_key else "● Not configured"
        )
        status_color = "#a6e3a1" if self.cfg.has_gemini_key else "#f38ba8"
        self.ai_status_label.setStyleSheet(f"color: {status_color}; font-size: 12px;")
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

        return left

    # ═══════════════════════════════════════════════════════════════
    # SUB-MODULE REGISTRATION
    # ═══════════════════════════════════════════════════════════════

    def add_sub_tab(self, name: str, widget: QWidget, label: str, position: int = 99):
        self._sub_tabs.append((position, name, widget, label))
        self._sub_tabs.sort(key=lambda x: x[0])
        self.tab_widget.clear()
        for pos, name, w, lbl in self._sub_tabs:
            self.tab_widget.addTab(w, lbl)

    def _load_sub_modules(self):
        submodules_path = Path(__file__).parent / "submodules"
        if not submodules_path.exists():
            return

        for module_info in pkgutil.iter_modules([str(submodules_path)]):
            try:
                mod = importlib.import_module(
                    f"modules.publisher.submodules.{module_info.name}"
                )
                if hasattr(mod, "register"):
                    widget = mod.register(self)
                    if widget and hasattr(widget, "set_publisher"):
                        widget.set_publisher(self)
            except Exception as e:
                print(f"Failed to load publisher sub-module {module_info.name}: {e}")

        self._connect_sub_modules()

    def _connect_sub_modules(self):
        """Wire up Gallery's upload_requested signal to Publisher."""
        for _, name, widget, _ in self._sub_tabs:
            if name == "gallery" and hasattr(widget, "upload_requested"):
                widget.upload_requested.connect(self._on_queue_upload)
                break

    # ═══════════════════════════════════════════════════════════════
    # PUBLIC API FOR SUB-MODULES
    # ═══════════════════════════════════════════════════════════════

    def get_queue_path(self) -> str:
        return self._get_queue_path()

    def log_to_all(self, level: str, message: str):
        """Broadcast log to all sub-modules that have append_log."""
        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "append_log"):
                widget.append_log(level, message)

    def refresh_gallery(self):
        """Tell the gallery sub-module to reload."""
        for _, name, widget, _ in self._sub_tabs:
            if name == "gallery" and hasattr(widget, "load_directory"):
                widget.load_directory(self._get_queue_path())
                break

    # ═══════════════════════════════════════════════════════════════
    # BLOG LIST
    # ═══════════════════════════════════════════════════════════════

    def _load_blog_list(self):
        """Fetch available blogs from Tumblr API."""
        self.blog_combo.clear()
        self.blog_combo.setEnabled(False)

        # Try to get blogs from API
        try:
            from .service import PublisherService
            service = PublisherService(blog_name="")
            if service.is_ready:
                blogs = service.get_user_blogs()
                service.close()

                if blogs:
                    for blog in blogs:
                        name = blog["name"]
                        title = blog.get("title", name)
                        label = f"{title} ({name})" if title != name else name
                        if blog.get("primary"):
                            label = f"★ {label}"
                        self.blog_combo.addItem(label, name)

                    self.blog_combo.setEnabled(True)
                    return
                else:
                    service.close()
            else:
                service.close()
        except Exception:
            pass

        # Fallback: use profiles from config
        for p in self.cfg.profiles:
            name = p.get("name", "")
            if name:
                self.blog_combo.addItem(name, name)

        if self.blog_combo.count() == 0:
            self.blog_combo.addItem("No blogs found — check API keys")
            self.blog_combo.setEnabled(False)
        else:
            self.blog_combo.setEnabled(True)

    def _get_selected_blog(self) -> str:
        """Get the actual blog name from the combo."""
        data = self.blog_combo.currentData()
        if data:
            return data
        return self.blog_combo.currentText()

    # ═══════════════════════════════════════════════════════════════
    # QUEUE PATH
    # ═══════════════════════════════════════════════════════════════

    def _browse_queue(self):
        directory = QFileDialog.getExistingDirectory(self, "Select Queue Folder", ".")
        if directory:
            pub = self.cfg.publisher_settings
            pub["queue_dir"] = directory
            self.cfg.publisher_settings = pub
            self.cfg.save()
            self.queue_path_label.setText(directory)

    def _open_queue_folder(self):
        path = self._get_queue_path()
        if os.path.exists(path):
            system = platform.system()
            if system == "Darwin":
                subprocess.Popen(["open", path])
            elif system == "Windows":
                os.startfile(path)
            else:
                subprocess.Popen(["xdg-open", path])

    def _get_queue_path(self) -> str:
        pub = self.cfg.publisher_settings
        return pub.get("queue_dir", "queue")

    def _validate_folders(self) -> bool:
        pub = self.cfg.publisher_settings
        queue = Path(pub.get("queue_dir", "queue")).resolve()
        uploaded = Path(pub.get("uploaded_dir", "uploaded")).resolve()

        if queue == uploaded:
            QMessageBox.warning(
                self,
                "Invalid Configuration",
                "Queue folder and Uploaded folder cannot be the same.\n"
                "This would create an infinite loop.\n\n"
                "Please set different directories."
            )
            return False
        return True

    # ═══════════════════════════════════════════════════════════════
    # GEMINI QUOTA
    # ═══════════════════════════════════════════════════════════════

    def _get_seconds_until_quota_reset(self) -> int:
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
        self._update_quota_display()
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
        self.log_to_all("INFO", "🔄 Gemini daily quota reset")
        self._start_quota_reset_timer()

    def _check_gemini_status(self):
        if self.cfg.has_gemini_key and self.cfg.ai_enabled:
            self.ai_status_label.setText("● Ready")
            self.ai_status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")
            self._update_quota_display()
            if self._quota_reset_timer is None:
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
        QTimer.singleShot(60000, self._reset_minute_count)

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
        blog = self._get_selected_blog()
        if not blog or blog.startswith("No "):
            QMessageBox.warning(self, "Missing Blog", "No blogs available. Check your API keys in Settings.")
            return

        if not self._validate_folders():
            return

        self._set_running(True)
        self._check_gemini_status()

        self.worker = PublisherWorker(blog_name=blog)
        self.worker.set_scan()
        self.worker.log_message.connect(self.log_to_all)
        self.worker.status_update.connect(self._update_status)
        self.worker.scan_complete.connect(self._on_scan_complete)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_scan_complete(self, files: list):
        self._set_running(False)
        self.refresh_gallery()

    def _on_upload(self):
        blog = self._get_selected_blog()
        if not blog or blog.startswith("No "):
            QMessageBox.warning(self, "Missing Blog", "No blogs available. Check your API keys in Settings.")
            return

        if not self._validate_folders():
            return

        state = self.state_combo.currentData()
        caption = self.caption_input.toPlainText().strip() or None
        use_npf = self.npf_cb.isChecked()

        ai_enabled = self.ai_enabled_cb.isChecked()
        self.cfg.ai_enabled = ai_enabled
        self.cfg.save()

        self._set_running(True)
        self._check_gemini_status()

        if ai_enabled and not caption:
            self.log_to_all("INFO", "🤖 AI captions enabled — using Gemini")

        if use_npf:
            self.log_to_all("INFO", "📦 Using NPF content block format")

        self.worker = PublisherWorker(blog_name=blog)
        self.worker.set_upload_all(state=state, caption=caption, use_npf=use_npf)
        self.worker.log_message.connect(self.log_to_all)
        self.worker.progress_update.connect(
            lambda cur, tot: self.log_to_all("INFO", f"Progress: {cur}/{tot}")
        )
        self.worker.upload_complete.connect(self._on_upload_done)
        self.worker.caption_generated.connect(self._increment_request_count)
        self.worker.status_update.connect(self._update_status)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_upload_done(self, count: int):
        self._set_running(False)
        self.log_to_all("INFO", f"✅ Upload complete: {count} file(s) uploaded.")
        self.refresh_gallery()
        emit("publisher.upload_complete", {"count": count})

    def _on_queue_upload(self, items: list):
        blog = self._get_selected_blog()
        if not blog or blog.startswith("No "):
            QMessageBox.warning(self, "Missing Blog", "No blogs available. Check your API keys in Settings.")
            return

        state = self.state_combo.currentData()
        use_npf = self.npf_cb.isChecked()

        self._set_running(True)
        self.log_to_all("INFO", f"Uploading {len(items)} selected file(s)...")
        if use_npf:
            self.log_to_all("INFO", "📦 Using NPF content block format")

        self.worker = PublisherWorker(blog_name=blog)
        self.worker.set_upload_selected(items=items, state=state, use_npf=use_npf)
        self.worker.log_message.connect(self.log_to_all)
        self.worker.progress_update.connect(
            lambda cur, tot: self.log_to_all("INFO", f"Progress: {cur}/{tot}")
        )
        self.worker.upload_complete.connect(self._on_upload_done)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_stop(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.log_to_all("INFO", "Stopping after current upload...")

    def _on_clear_queue(self):
        reply = QMessageBox.question(
            self,
            "Clear Queue",
            "Remove all queued files from the database?\n\n"
            "(Files themselves are NOT deleted from disk.)",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            db_path = Path(self._get_queue_path()).parent / "publisher.db"
            db = PublisherDatabase(db_path)
            db.init_tables()
            db.clear_queue()
            db.close()

            self.queued_label.setText("0")
            self.refresh_gallery()
            self.log_to_all("INFO", "Queue cleared successfully.")

    def _update_status(self, status: dict):
        self.queued_label.setText(str(status.get("queued", 0)))
        self.uploaded_label.setText(str(status.get("uploaded", 0)))
        self.skipped_label.setText(str(status.get("skipped", 0)))

    def _on_error(self, message: str):
        self._set_running(False)
        self.log_to_all("ERROR", message)
        QMessageBox.critical(self, "Error", message)

    def _set_running(self, running: bool):
        self.scan_btn.setEnabled(not running)
        self.upload_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.clear_queue_btn.setEnabled(not running)

    def _on_ai_toggle(self, state):
        self.cfg.ai_enabled = bool(state)
        self.cfg.save()
        self._check_gemini_status()

    def showEvent(self, event):
        super().showEvent(event)
        self._load_blog_list()
        self._check_gemini_status()