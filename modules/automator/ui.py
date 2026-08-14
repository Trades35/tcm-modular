"""
Automator UI — automated queue management with scanner, scheduler, and upload.
Uses sub-modules for Gallery and Log — matches Publisher/Archiver pattern.
"""

import importlib
import os
import pkgutil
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
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.config import get_config
from .worker import AutomatorWorker
from ..publisher.database import PublisherDatabase


class AutomatorWidget(QWidget):
    """Automator — automated queue management window."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self.worker = None
        self._sub_tabs = []
        self._schedule_timer = None
        self._scheduled = False

        self._setup_ui()
        self._load_blog_list()
        self._load_status()
        self._load_folder_tags()
        self._load_sub_modules()

    def _setup_ui(self):
        """Build the Automator UI from scratch."""
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(8)

        # ── Top: Queue folder bar ──────────────────────────────
        top_bar = self._build_top_bar()
        main_layout.addWidget(top_bar)

        # ── Splitter: Left (controls) | Right (sub-modules) ────
        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_panel = self._build_left_panel()
        splitter.addWidget(left_panel)

        right_panel = self._build_right_panel()
        splitter.addWidget(right_panel)

        splitter.setSizes([350, 750])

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
        """
        Build the left panel with ALL controls visible.
        Wrapped in a QScrollArea so it scrolls when content overflows.
        """
        # ── Create the scroll container ──────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setStyleSheet("""
            QScrollArea {
                border: none;
                background-color: transparent;
            }
            QScrollArea > QWidget > QWidget {
                background-color: transparent;
            }
        """)

        # ── The actual panel content ─────────────────────────────
        panel = QWidget()
        panel.setMinimumWidth(280)
        panel.setMaximumWidth(380)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # ── Blog selector ──────────────────────────────────────
        blog_group = QGroupBox("Target Blog")
        blog_form = QFormLayout(blog_group)
        blog_form.setSpacing(6)
        self.blog_combo = QComboBox()
        self.blog_combo.setMinimumWidth(180)
        blog_form.addRow("Blog:", self.blog_combo)
        layout.addWidget(blog_group)

        # ── Queue Status ────────────────────────────────────────
        status_group = QGroupBox("Queue Status")
        status_layout = QFormLayout(status_group)
        status_layout.setSpacing(4)
        self.queued_label = QLabel("0")
        self.uploaded_label = QLabel("0")
        self.skipped_label = QLabel("0")
        status_layout.addRow("Queued:", self.queued_label)
        status_layout.addRow("Uploaded:", self.uploaded_label)
        status_layout.addRow("Skipped:", self.skipped_label)
        layout.addWidget(status_group)

        # ── Folder Auto-Tags ─────────────────────────────────────
        ft_group = QGroupBox("Folder Auto-Tags")
        ft_group.setMinimumHeight(200)
        ft_layout = QVBoxLayout(ft_group)
        ft_layout.setSpacing(6)

        ft_help = QLabel(
            "Map folder names to tags.\n"
            "Add 'mature:adult' or 'mature:safe' to override.\n"
            "🆕 New folders auto-tag on scan."
        )
        ft_help.setStyleSheet("color: #6c7086; font-size: 10px;")
        ft_help.setWordWrap(True)
        ft_layout.addWidget(ft_help)

        # ── Scroll area for the editor ──────────────────────────
        ft_scroll = QScrollArea()
        ft_scroll.setWidgetResizable(True)
        ft_scroll.setMinimumHeight(120)
        ft_scroll.setStyleSheet("""
            QScrollArea {
                border: 1px solid #313244;
                border-radius: 4px;
                background-color: #1e1e2e;
            }
            QScrollArea > QWidget > QWidget {
                background-color: transparent;
            }
        """)

        ft_editor_container = QWidget()
        ft_editor_container.setStyleSheet("background: transparent;")
        ft_editor_layout = QVBoxLayout(ft_editor_container)
        ft_editor_layout.setContentsMargins(4, 4, 4, 4)

        self.folder_tags_edit = QPlainTextEdit()
        self.folder_tags_edit.setPlaceholderText(
            "cars: cars, luxury, lifestyle\n"
            "adult: adult, mature, 18plus, mature:adult\n"
            "nature: nature, outdoors, mature:safe"
        )
        self.folder_tags_edit.setStyleSheet("""
            QPlainTextEdit {
                background-color: #1e1e2e;
                color: #cdd6f4;
                border: none;
                font-size: 12px;
                padding: 4px;
            }
        """)
        self.folder_tags_edit.setMinimumHeight(100)
        self._load_folder_tags()

        ft_editor_layout.addWidget(self.folder_tags_edit)
        ft_scroll.setWidget(ft_editor_container)
        ft_layout.addWidget(ft_scroll)

        # ── Save button ──────────────────────────────────────────
        save_ft_btn = QPushButton("💾  Save Folder Tags")
        save_ft_btn.setFixedHeight(32)
        save_ft_btn.clicked.connect(self._save_folder_tags)
        ft_layout.addWidget(save_ft_btn)

        layout.addWidget(ft_group)

        # ── Schedule ──────────────────────────────────────────────
        sched_group = QGroupBox("Schedule")
        sched_layout = QVBoxLayout(sched_group)
        sched_layout.setSpacing(6)

        self.schedule_cb = QCheckBox("Enable scheduled runs")
        self.schedule_cb.toggled.connect(self._on_schedule_toggled)
        sched_layout.addWidget(self.schedule_cb)

        interval_row = QHBoxLayout()
        interval_row.setSpacing(6)
        interval_row.addWidget(QLabel("Interval (min):"))
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(5, 1440)
        self.interval_spin.setValue(60)
        self.interval_spin.setEnabled(False)
        self.schedule_cb.toggled.connect(self.interval_spin.setEnabled)
        self.interval_spin.valueChanged.connect(self._on_interval_changed)
        interval_row.addWidget(self.interval_spin)
        interval_row.addStretch()
        sched_layout.addLayout(interval_row)

        self.countdown_label = QLabel("")
        self.countdown_label.setStyleSheet("color: #f9e2af; font-size: 12px;")
        self.countdown_label.setVisible(False)
        sched_layout.addWidget(self.countdown_label)

        layout.addWidget(sched_group)

        # ── ACTIONS ──────────────────────────────────────────────
        actions_group = QGroupBox("Actions")
        actions_layout = QVBoxLayout(actions_group)
        actions_layout.setSpacing(6)

        self.scan_btn = QPushButton("🔍  Scan for New Files")
        self.scan_btn.setMinimumHeight(32)
        self.scan_btn.clicked.connect(self._on_scan)
        actions_layout.addWidget(self.scan_btn)

        self.upload_btn = QPushButton("📤  Upload All Queued")
        self.upload_btn.setObjectName("primaryButton")
        self.upload_btn.setMinimumHeight(32)
        self.upload_btn.clicked.connect(self._on_upload_all)
        actions_layout.addWidget(self.upload_btn)

        self.stop_btn = QPushButton("⏹  Stop")
        self.stop_btn.setObjectName("dangerButton")
        self.stop_btn.setMinimumHeight(32)
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop)
        actions_layout.addWidget(self.stop_btn)

        layout.addWidget(actions_group)

        # ── Clear Queue ──────────────────────────────────────────
        clear_btn = QPushButton("🗑  Clear Queue")
        clear_btn.setMinimumHeight(32)
        clear_btn.clicked.connect(self._on_clear_queue)
        layout.addWidget(clear_btn)

        # ── Push everything up ──────────────────────────────────
        layout.addStretch()

        # ── Set the panel as the scroll widget ──────────────────
        scroll.setWidget(panel)

        return scroll

    def _build_right_panel(self) -> QWidget:
        """
        Build the right panel with sub-module tabs.
        This matches the Publisher/Archiver pattern.
        """
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)

        self.tab_widget = QTabWidget()
        self.tab_widget.setDocumentMode(True)
        layout.addWidget(self.tab_widget)

        return panel

    # ═══════════════════════════════════════════════════════════════════
    # SUB-MODULE REGISTRATION
    # ═══════════════════════════════════════════════════════════════════

    def add_sub_tab(self, name: str, widget: QWidget, label: str, position: int = 99):
        """Register a sub-module tab."""
        self._sub_tabs.append((position, name, widget, label))
        self._sub_tabs.sort(key=lambda x: x[0])
        self.tab_widget.clear()
        for pos, name, w, lbl in self._sub_tabs:
            self.tab_widget.addTab(w, lbl)

    def _load_sub_modules(self):
        """Auto-discover and load sub-modules from the submodules folder."""
        submodules_path = Path(__file__).parent / "submodules"
        if not submodules_path.exists():
            return

        for module_info in pkgutil.iter_modules([str(submodules_path)]):
            try:
                mod = importlib.import_module(
                    f"modules.automator.submodules.{module_info.name}"
                )
                if hasattr(mod, "register"):
                    widget = mod.register(self)
                    if hasattr(widget, "set_automator"):
                        widget.set_automator(self)
            except Exception as e:
                print(f"Failed to load automator sub-module {module_info.name}: {e}")

        self._connect_sub_modules()

    def _connect_sub_modules(self):
        """Connect signals from sub-modules."""
        for _, name, widget, _ in self._sub_tabs:
            if name == "gallery" and hasattr(widget, "upload_requested"):
                widget.upload_requested.connect(self._on_upload_selected)
                break

    # ═══════════════════════════════════════════════════════════════════
    # PUBLIC API FOR SUB-MODULES
    # ═══════════════════════════════════════════════════════════════════

    def get_queue_path(self) -> str:
        return self._get_queue_path()

    def get_selected_blog(self) -> str:
        return self._get_selected_blog()

    def log_to_all(self, level: str, message: str):
        """Broadcast log messages to all sub-modules."""
        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "append_log"):
                widget.append_log(level, message)

    def refresh_gallery(self):
        """Refresh the gallery sub-module."""
        for _, name, widget, _ in self._sub_tabs:
            if name == "gallery" and hasattr(widget, "load_directory"):
                widget.load_directory(self._get_queue_path())
                break

    def update_queue_status(self, status: dict):
        """Update the queue status labels."""
        self.queued_label.setText(str(status.get("queued", 0)))
        self.uploaded_label.setText(str(status.get("uploaded", 0)))
        self.skipped_label.setText(str(status.get("skipped", 0)))

    # ═══════════════════════════════════════════════════════════════════
    # HELPERS
    # ═══════════════════════════════════════════════════════════════════

    def _get_queue_path(self) -> str:
        pub = self.cfg.get_module_settings("publisher")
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

        self.update_queue_status(status)

    def _load_status(self):
        self._update_status()

    def _set_running(self, running: bool):
        self.scan_btn.setEnabled(not running)
        self.upload_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)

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
        self.refresh_gallery()
        self._update_status()
        self._load_folder_tags()
        self.log_to_all("INFO", "🔄 Refreshed.")

    # ═══════════════════════════════════════════════════════════════════
    # ACTIONS
    # ═══════════════════════════════════════════════════════════════════

    def _on_scan(self):
        blog = self._get_selected_blog()
        if not blog or blog.startswith("No "):
            QMessageBox.warning(self, "Missing Blog", "No blogs available. Check your API keys in Settings.")
            return

        self._set_running(True)
        self.log_to_all("INFO", "🔄 Scanning queue folder...")

        self.worker = AutomatorWorker(blog_name=blog)
        self.worker.set_scan()
        self.worker.log_message.connect(self.log_to_all)
        self.worker.status_update.connect(self._update_status)
        self.worker.scan_complete.connect(self._on_scan_complete)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_scan_complete(self, files: list):
        self._set_running(False)
        self.log_to_all("INFO", f"✅ Scan complete. Found {len(files)} new file(s).")
        self.refresh_gallery()
        self._update_status()

    def _on_upload_all(self):
        blog = self._get_selected_blog()
        if not blog or blog.startswith("No "):
            QMessageBox.warning(self, "Missing Blog", "No blogs available. Check your API keys in Settings.")
            return

        self._set_running(True)
        self.log_to_all("INFO", "📤 Uploading queued files...")

        self.worker = AutomatorWorker(blog_name=blog)
        self.worker.set_upload_all()
        self.worker.log_message.connect(self.log_to_all)
        self.worker.upload_complete.connect(self._on_upload_done)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_upload_selected(self, items: list):
        """Handle upload from gallery selection."""
        blog = self._get_selected_blog()
        if not blog or blog.startswith("No "):
            QMessageBox.warning(self, "Missing Blog", "No blogs available. Check your API keys in Settings.")
            return

        self._set_running(True)
        self.log_to_all("INFO", f"📤 Uploading {len(items)} selected file(s)...")

        self.worker = AutomatorWorker(blog_name=blog)
        self.worker.set_upload_selected(items)
        self.worker.log_message.connect(self.log_to_all)
        self.worker.upload_complete.connect(self._on_upload_done)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_upload_done(self, count: int):
        self._set_running(False)
        self.log_to_all("INFO", f"✅ Upload complete: {count} file(s) uploaded.")
        self.refresh_gallery()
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
                self.log_to_all("INFO", "🗑 Queue cleared successfully.")
                self.refresh_gallery()
            except Exception as e:
                self.log_to_all("ERROR", f"Failed to clear queue: {e}")

    def _on_stop(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.log_to_all("INFO", "⏹ Stopped by user.")
            self._set_running(False)

    def _on_error(self, message: str):
        self._set_running(False)
        self.log_to_all("ERROR", message)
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
        self.log_to_all("INFO", f"⏰ Scheduled runs every {self.interval_spin.value()} minutes")

    def _stop_schedule(self):
        if self._schedule_timer:
            self._schedule_timer.stop()
            self._schedule_timer = None
        if hasattr(self, '_countdown_ticker') and self._countdown_ticker:
            self._countdown_ticker.stop()
        self._scheduled = False
        self.countdown_label.setVisible(False)
        self.log_to_all("INFO", "⏰ Schedule stopped")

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
        self.refresh_gallery()