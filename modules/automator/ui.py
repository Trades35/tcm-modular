"""
Automator UI — automated queue management with gallery, scanner, and scheduler.
"""

import os
import subprocess
import platform
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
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
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.config import get_config
from .worker import AutomatorWorker
from .submodules.gallery.ui import SimpleGallery
from ..publisher.database import PublisherDatabase


class AutomatorWidget(QWidget):
    """Automator — automated queue management window."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self.worker = None
        self._schedule_timer = None
        self._scheduled = False

        self._setup_ui()
        self._load_blog_list()
        self._load_status()
        self._load_folder_tags()

    def _setup_ui(self):
        """Build the Automator UI from scratch."""
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(8)

        # ── Top: Queue folder bar ──────────────────────────────
        top_bar = self._build_top_bar()
        main_layout.addWidget(top_bar)

        # ── Splitter: Left (controls) | Right (gallery + log) ──
        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_panel = self._build_left_panel()
        splitter.addWidget(left_panel)

        right_panel = self._build_right_panel()
        splitter.addWidget(right_panel)

        # ── Let Qt handle the sizes ──────────────────────────────
        main_layout.addWidget(splitter, stretch=1)

    def _build_top_bar(self) -> QWidget:
        """Build the top bar with queue folder path and actions."""
        bar = QWidget()
        bar.setStyleSheet("background-color: #181825; border-radius: 6px;")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 8, 12, 8)

        layout.addWidget(QLabel("📂 Queue Folder:"))

        self.queue_path_label = QLabel(self._get_queue_path())
        self.queue_path_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        layout.addWidget(self.queue_path_label, stretch=1)

        open_btn = QPushButton("📂 Open")
        open_btn.setFixedWidth(80)
        open_btn.clicked.connect(self._open_queue_folder)
        layout.addWidget(open_btn)

        refresh_btn = QPushButton("🔄 Refresh")
        refresh_btn.setFixedWidth(80)
        refresh_btn.clicked.connect(self._on_refresh)
        layout.addWidget(refresh_btn)

        return bar

    def _build_left_panel(self) -> QWidget:
        """Build the left panel with status, tags, schedule, and actions."""
        # ── Wrap the entire panel in a scroll area ──────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        content = QWidget()
        content.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # ── Blog selector ──────────────────────────────────────
        blog_group = QGroupBox("Target Blog")
        blog_form = QFormLayout(blog_group)
        self.blog_combo = QComboBox()
        self.blog_combo.setMinimumWidth(180)
        blog_form.addRow("Blog:", self.blog_combo)
        layout.addWidget(blog_group)

        # ── Queue Status ────────────────────────────────────────
        status_group = QGroupBox("Queue Status")
        status_layout = QFormLayout(status_group)
        self.queued_label = QLabel("0")
        self.uploaded_label = QLabel("0")
        self.skipped_label = QLabel("0")
        status_layout.addRow("Queued:", self.queued_label)
        status_layout.addRow("Uploaded:", self.uploaded_label)
        status_layout.addRow("Skipped:", self.skipped_label)
        layout.addWidget(status_group)

        # ── Folder Auto-Tags ─────────────────────────────────────
        ft_group = QGroupBox("Folder Auto-Tags")
        ft_layout = QVBoxLayout(ft_group)

        ft_help = QLabel(
            "Map folder names to tags.\n"
            "Add 'mature:adult' or 'mature:safe' to override."
        )
        ft_help.setStyleSheet("color: #6c7086; font-size: 10px;")
        ft_help.setWordWrap(True)
        ft_layout.addWidget(ft_help)

        ft_scroll = QScrollArea()
        ft_scroll.setWidgetResizable(True)
        ft_scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        ft_scroll.setMinimumHeight(150)

        ft_editor_container = QWidget()
        ft_editor_container.setStyleSheet("background: transparent;")
        ft_editor_layout = QVBoxLayout(ft_editor_container)
        ft_editor_layout.setContentsMargins(0, 0, 0, 0)

        self.folder_tags_edit = QPlainTextEdit()
        self.folder_tags_edit.setPlaceholderText(
            "cars: cars, luxury, lifestyle\n"
            "adult: adult, mature, 18plus, mature:adult"
        )
        self.folder_tags_edit.setStyleSheet("""
            QPlainTextEdit {
                background-color: #1e1e2e;
                color: #cdd6f4;
                border: 1px solid #313244;
                border-radius: 4px;
                font-size: 12px;
                padding: 4px;
            }
        """)
        self.folder_tags_edit.setMinimumHeight(120)
        self._load_folder_tags()

        ft_editor_layout.addWidget(self.folder_tags_edit)
        ft_scroll.setWidget(ft_editor_container)
        ft_layout.addWidget(ft_scroll)

        save_ft_btn = QPushButton("💾  Save Folder Tags")
        save_ft_btn.clicked.connect(self._save_folder_tags)
        ft_layout.addWidget(save_ft_btn)

        layout.addWidget(ft_group)

        # ── Schedule ──────────────────────────────────────────────
        sched_group = QGroupBox("Schedule")
        sched_layout = QVBoxLayout(sched_group)

        self.schedule_cb = QCheckBox("Enable scheduled runs")
        self.schedule_cb.toggled.connect(self._on_schedule_toggled)
        sched_layout.addWidget(self.schedule_cb)

        interval_row = QHBoxLayout()
        interval_row.addWidget(QLabel("Interval (min):"))
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(5, 1440)
        self.interval_spin.setValue(60)
        self.interval_spin.setEnabled(False)
        self.schedule_cb.toggled.connect(self.interval_spin.setEnabled)
        self.interval_spin.valueChanged.connect(self._on_interval_changed)
        interval_row.addWidget(self.interval_spin)
        sched_layout.addLayout(interval_row)

        self.countdown_label = QLabel("")
        self.countdown_label.setStyleSheet("color: #f9e2af; font-size: 12px;")
        self.countdown_label.setVisible(False)
        sched_layout.addWidget(self.countdown_label)

        layout.addWidget(sched_group)

        # ── Actions ──────────────────────────────────────────────
        actions_group = QGroupBox("Actions")
        actions_layout = QVBoxLayout(actions_group)

        self.scan_btn = QPushButton("🔍  Scan for New Files")
        self.scan_btn.clicked.connect(self._on_scan)
        actions_layout.addWidget(self.scan_btn)

        self.upload_btn = QPushButton("📤  Upload All Queued")
        self.upload_btn.setObjectName("primaryButton")
        self.upload_btn.clicked.connect(self._on_upload_all)
        actions_layout.addWidget(self.upload_btn)

        self.stop_btn = QPushButton("⏹  Stop")
        self.stop_btn.setObjectName("dangerButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop)
        actions_layout.addWidget(self.stop_btn)

        layout.addWidget(actions_group)

        # ── Clear Queue ──────────────────────────────────────────
        clear_btn = QPushButton("🗑  Clear Queue")
        clear_btn.clicked.connect(self._on_clear_queue)
        layout.addWidget(clear_btn)

        layout.addStretch()

        # ── Set the content and return the scroll area ──────────────
        scroll.setWidget(content)
        return scroll

    def _build_right_panel(self) -> QWidget:
        """Build the right panel with gallery and log."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # ── Gallery ──────────────────────────────────────────────
        gallery_group = QGroupBox("🖼️ Gallery")
        gallery_layout = QVBoxLayout(gallery_group)

        self.gallery = SimpleGallery()
        self.gallery.load_directory(self._get_queue_path())
        self.gallery.selection_changed.connect(self._on_selection_changed)
        gallery_layout.addWidget(self.gallery)

        layout.addWidget(gallery_group)

        # ── Log ──────────────────────────────────────────────────
        log_group = QGroupBox("📋 Log")
        log_layout = QVBoxLayout(log_group)
        self.log_edit = QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        self.log_edit.setMaximumBlockCount(1000)
        log_layout.addWidget(self.log_edit)
        layout.addWidget(log_group, stretch=1)

        return panel

    # ═══════════════════════════════════════════════════════════════════
    # HELPERS
    # ═══════════════════════════════════════════════════════════════════

    def _get_queue_path(self) -> str:
        pub = self.cfg.publisher_settings
        return pub.get("queue_dir", "queue")

    def _get_selected_blog(self) -> str:
        data = self.blog_combo.currentData()
        if data:
            return data
        return self.blog_combo.currentText()

    def _update_status(self, status: dict = None):
        if status is None:
            try:
                queue_dir = self._get_queue_path()
                db_path = Path(queue_dir).resolve().parent / "publisher.db"
                if db_path.exists():
                    db = PublisherDatabase(db_path)
                    db.init_tables()
                    status = db.get_upload_status()
                    db.close()
                else:
                    status = {"queued": 0, "uploaded": 0, "skipped": 0}
            except Exception:
                status = {"queued": 0, "uploaded": 0, "skipped": 0}

        self.queued_label.setText(str(status.get("queued", 0)))
        self.uploaded_label.setText(str(status.get("uploaded", 0)))
        self.skipped_label.setText(str(status.get("skipped", 0)))

    def _load_status(self):
        self._update_status()

    def _log(self, level: str, message: str):
        self.log_edit.appendPlainText(f"[{level.upper():7s}] {message}")

    def _set_running(self, running: bool):
        self.scan_btn.setEnabled(not running)
        self.upload_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)

    def _on_selection_changed(self, selected: list):
        """Update UI when gallery selection changes."""
        pass

    # ═══════════════════════════════════════════════════════════════════
    # BLOG LIST
    # ═══════════════════════════════════════════════════════════════════

    def _load_blog_list(self):
        self.blog_combo.clear()
        self.blog_combo.setEnabled(False)

        try:
            from ..publisher.service import PublisherService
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

        for p in self.cfg.profiles:
            name = p.get("name", "")
            if name:
                self.blog_combo.addItem(name, name)

        if self.blog_combo.count() == 0:
            self.blog_combo.addItem("No blogs found — check API keys")
            self.blog_combo.setEnabled(False)
        else:
            self.blog_combo.setEnabled(True)

    # ═══════════════════════════════════════════════════════════════════
    # FOLDER TAGS
    # ═══════════════════════════════════════════════════════════════════

    def _load_folder_tags(self):
        queue_dir = self._get_queue_path()
        db_path = Path(queue_dir).resolve().parent / "publisher.db"
        if db_path.exists():
            try:
                db = PublisherDatabase(db_path)
                db.init_tables()
                existing = db.get_folder_tags()
                db.close()
                if existing:
                    lines = [f"{k}: {v}" for k, v in existing.items()]
                    self.folder_tags_edit.setPlainText("\n".join(lines))
            except Exception:
                pass

    def _save_folder_tags(self):
        raw = self.folder_tags_edit.toPlainText().strip()
        mappings = {}
        for line in raw.split("\n"):
            line = line.strip()
            if ":" in line:
                folder, tags = line.split(":", 1)
                folder = folder.strip()
                tags = tags.strip()
                if folder and tags:
                    mappings[folder] = tags

        queue_dir = self._get_queue_path()
        db_path = Path(queue_dir).resolve().parent / "publisher.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)

        try:
            db = PublisherDatabase(db_path)
            db.init_tables()
            db.set_folder_tags(mappings)
            db.close()
            QMessageBox.information(self, "Saved", f"Saved {len(mappings)} folder tag mapping(s).")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to save folder tags: {e}")

    # ═══════════════════════════════════════════════════════════════════
    # QUEUE FOLDER
    # ═══════════════════════════════════════════════════════════════════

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

    def _on_refresh(self):
        self.gallery.load_directory(self._get_queue_path())
        self._update_status()
        self._load_folder_tags()
        self._log("INFO", "🔄 Refreshed.")

    # ═══════════════════════════════════════════════════════════════════
    # ACTIONS
    # ═══════════════════════════════════════════════════════════════════

    def _on_scan(self):
        blog = self._get_selected_blog()
        if not blog or blog.startswith("No "):
            QMessageBox.warning(self, "Missing Blog", "No blogs available. Check your API keys in Settings.")
            return

        self._set_running(True)
        self._log("INFO", "🔄 Scanning queue folder...")

        self.worker = AutomatorWorker(blog_name=blog)
        self.worker.set_scan()
        self.worker.log_message.connect(self._log)
        self.worker.status_update.connect(self._update_status)
        self.worker.scan_complete.connect(self._on_scan_complete)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_scan_complete(self, files: list):
        self._set_running(False)
        self._log("INFO", f"✅ Scan complete. Found {len(files)} new file(s).")
        self.gallery.load_directory(self._get_queue_path())
        self._update_status()

    def _on_upload_all(self):
        blog = self._get_selected_blog()
        if not blog or blog.startswith("No "):
            QMessageBox.warning(self, "Missing Blog", "No blogs available. Check your API keys in Settings.")
            return

        self._set_running(True)
        self._log("INFO", "📤 Uploading queued files...")

        self.worker = AutomatorWorker(blog_name=blog)
        self.worker.set_upload_all()
        self.worker.log_message.connect(self._log)
        self.worker.upload_complete.connect(self._on_upload_done)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_upload_selected(self, items: list):
        blog = self._get_selected_blog()
        if not blog or blog.startswith("No "):
            QMessageBox.warning(self, "Missing Blog", "No blogs available. Check your API keys in Settings.")
            return

        self._set_running(True)
        self._log("INFO", f"📤 Uploading {len(items)} selected file(s)...")

        self.worker = AutomatorWorker(blog_name=blog)
        self.worker.set_upload_selected(items)
        self.worker.log_message.connect(self._log)
        self.worker.upload_complete.connect(self._on_upload_done)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_upload_done(self, count: int):
        self._set_running(False)
        self._log("INFO", f"✅ Upload complete: {count} file(s) uploaded.")
        self.gallery.load_directory(self._get_queue_path())
        self._update_status()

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
            queue_dir = self._get_queue_path()
            db_path = Path(queue_dir).resolve().parent / "publisher.db"
            try:
                db = PublisherDatabase(db_path)
                db.init_tables()
                db.clear_queue()
                db.close()
                self._update_status({"queued": 0, "uploaded": 0, "skipped": 0})
                self._log("INFO", "🗑 Queue cleared successfully.")
                self.gallery.load_directory(self._get_queue_path())
            except Exception as e:
                self._log("ERROR", f"Failed to clear queue: {e}")

    def _on_stop(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self._log("INFO", "⏹ Stopped by user.")
            self._set_running(False)

    def _on_error(self, message: str):
        self._set_running(False)
        self._log("ERROR", message)
        QMessageBox.critical(self, "Error", message)

    # ═══════════════════════════════════════════════════════════════════
    # SCHEDULE
    # ═══════════════════════════════════════════════════════════════════

    def _on_schedule_toggled(self, checked: bool):
        if checked:
            self._start_schedule()
        else:
            self._stop_schedule()

    def _start_schedule(self):
        interval_ms = self.interval_spin.value() * 60 * 1000
        self._schedule_timer = QTimer(self)
        self._schedule_timer.timeout.connect(self._scheduled_run)
        self._schedule_timer.start(interval_ms)
        self._scheduled = True
        self._countdown_seconds = self.interval_spin.value() * 60
        self.countdown_label.setVisible(True)
        self._update_countdown()
        self._countdown_ticker = QTimer(self)
        self._countdown_ticker.timeout.connect(self._tick_countdown)
        self._countdown_ticker.start(1000)
        self._log("INFO", f"⏰ Scheduled runs every {self.interval_spin.value()} minutes")

    def _stop_schedule(self):
        if self._schedule_timer:
            self._schedule_timer.stop()
            self._schedule_timer = None
        if hasattr(self, '_countdown_ticker') and self._countdown_ticker:
            self._countdown_ticker.stop()
        self._scheduled = False
        self.countdown_label.setVisible(False)
        self._log("INFO", "⏰ Schedule stopped")

    def _on_interval_changed(self, value: int):
        if self._scheduled:
            self._stop_schedule()
            self._start_schedule()

    def _scheduled_run(self):
        if self.worker and self.worker.isRunning():
            return
        self._on_scan()
        QTimer.singleShot(2000, self._scheduled_upload)
        self._countdown_seconds = self.interval_spin.value() * 60
        self._update_countdown()

    def _scheduled_upload(self):
        self._on_upload_all()

    def _tick_countdown(self):
        self._countdown_seconds -= 1
        if self._countdown_seconds <= 0:
            self._countdown_seconds = self.interval_spin.value() * 60
        self._update_countdown()

    def _update_countdown(self):
        mins = self._countdown_seconds // 60
        secs = self._countdown_seconds % 60
        self.countdown_label.setText(f"Next run in: {mins:02d}m {secs:02d}s")

    def showEvent(self, event):
        super().showEvent(event)
        self._load_blog_list()
        self._load_status()
        self._load_folder_tags()
        self.gallery.load_directory(self._get_queue_path())