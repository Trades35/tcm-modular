"""
Archiver UI — container with sub-module tabs.
Controls panel on the left, QTabWidget on the right.
Sub-modules register tabs via add_sub_tab().
"""

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.config import get_config
from core.events import emit
from .database import ArchiverDatabase
from .worker import ArchiverWorker


class ArchiverWidget(QWidget):
    """Archiver container — hosts sub-module tabs."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self.worker = None
        self._schedule_timer = None
        self._scheduled = False
        self._stop_after_post_id = None
        self._sub_tabs = []

        self.cfg.set_app_config_dir()

        self._setup_ui()
        self._load_profiles()
        self._restore_last_profile()
        self._load_sub_modules()

        # ── Force initial profile load after sub-modules are loaded ──
        current_profile = self.profile_combo.currentText()
        if current_profile and current_profile != "No profiles — add in Archiver":
            self._on_profile_changed(current_profile)

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        left = self._build_controls_panel()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(left)
        scroll.setMinimumWidth(100)
        scroll.setStyleSheet("QScrollArea { border: none; }")
        layout.addWidget(scroll, stretch=0)

        self.tab_widget = QTabWidget()
        self.tab_widget.setDocumentMode(True)
        layout.addWidget(self.tab_widget, stretch=1)

    def _build_controls_panel(self) -> QWidget:
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)

        # Blog profile
        profile_group = QGroupBox("Blog Profile")
        profile_layout = QFormLayout(profile_group)
        self.profile_combo = QComboBox()
        self.profile_combo.setMinimumWidth(180)
        self.profile_combo.currentTextChanged.connect(self._on_profile_changed)
        profile_layout.addRow("Blog:", self.profile_combo)
        profile_btns = QHBoxLayout()
        add_btn = QPushButton("+ Add")
        add_btn.clicked.connect(self._add_profile)
        profile_btns.addWidget(add_btn)
        remove_btn = QPushButton("- Remove")
        remove_btn.clicked.connect(self._remove_profile)
        profile_btns.addWidget(remove_btn)
        profile_layout.addRow("", profile_btns)
        left_layout.addWidget(profile_group)

        # Output directory
        output_group = QGroupBox("Output Directory")
        output_layout = QVBoxLayout(output_group)
        output_row = QHBoxLayout()
        self.output_label = QLabel("Not set")
        self.output_label.setWordWrap(True)
        self.output_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        output_row.addWidget(self.output_label, stretch=1)
        browse_btn = QPushButton("...")
        browse_btn.setFixedWidth(40)
        browse_btn.clicked.connect(self._browse_output)
        output_row.addWidget(browse_btn)
        output_layout.addLayout(output_row)
        left_layout.addWidget(output_group)

        # Download settings
        dl_group = QGroupBox("Download Settings")
        dl_layout = QFormLayout(dl_group)
        arc_settings = self.cfg.get_module_settings(
            "archiver",
            defaults={
                "default_limit": 1000,
                "default_batch_size": 20,
                "parallel_downloads": 4,
                "content_type": "all",
            },
        )
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(1, 999999)
        self.limit_spin.setValue(arc_settings.get("default_limit", 1000))
        self.limit_spin.setSingleStep(100)
        dl_layout.addRow("Post limit:", self.limit_spin)
        self.batch_spin = QSpinBox()
        self.batch_spin.setRange(1, 20)
        self.batch_spin.setValue(arc_settings.get("default_batch_size", 20))
        dl_layout.addRow("Batch size:", self.batch_spin)
        self.parallel_spin = QSpinBox()
        self.parallel_spin.setRange(1, 8)
        self.parallel_spin.setValue(arc_settings.get("parallel_downloads", 4))
        dl_layout.addRow("Parallel:", self.parallel_spin)
        self.type_combo = QComboBox()
        self.type_combo.addItem("All types", "all")
        self.type_combo.addItem("Photos only", "photo")
        self.type_combo.addItem("Videos only", "video")
        content_type = arc_settings.get("content_type", "all")
        for i in range(self.type_combo.count()):
            if self.type_combo.itemData(i) == content_type:
                self.type_combo.setCurrentIndex(i)
                break
        dl_layout.addRow("Content:", self.type_combo)
        left_layout.addWidget(dl_group)

        # ── Filters ──────────────────────────────────────
        filters_group = QGroupBox("Filters")
        filters_layout = QVBoxLayout(filters_group)

        self.skip_reblogs_cb = QCheckBox("Skip reblogged posts (original content only)")
        self.skip_reblogs_cb.setToolTip("Only download posts that are original to this blog, not reblogs from others")
        filters_layout.addWidget(self.skip_reblogs_cb)

        tags_row = QHBoxLayout()
        tags_row.addWidget(QLabel("Tags:"))
        self.tags_input = QLineEdit()
        self.tags_input.setPlaceholderText("e.g. lux-style, selfie, boba")
        self.tags_input.setToolTip("Only download posts tagged with these tags (comma-separated)")
        tags_row.addWidget(self.tags_input)
        filters_layout.addLayout(tags_row)

        date_row = QHBoxLayout()
        date_row.addWidget(QLabel("From:"))
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setSpecialValueText("Any")
        self.date_from.setDate(self.date_from.minimumDate())
        self.date_from.setToolTip("Only download posts from this date onward")
        date_row.addWidget(self.date_from)

        date_row.addWidget(QLabel("To:"))
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setSpecialValueText("Any")
        self.date_to.setDate(self.date_to.maximumDate())
        self.date_to.setToolTip("Only download posts up to this date")
        date_row.addWidget(self.date_to)
        filters_layout.addLayout(date_row)

        clear_dates_btn = QPushButton("Clear Date Range")
        clear_dates_btn.clicked.connect(self._clear_dates)
        filters_layout.addWidget(clear_dates_btn)

        left_layout.addWidget(filters_group)

        # Schedule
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
        left_layout.addWidget(sched_group)

        # Action buttons
        actions_group = QGroupBox("Actions")
        actions_layout = QVBoxLayout(actions_group)
        self.start_btn = QPushButton("▶  Start Download")
        self.start_btn.setObjectName("primaryButton")
        self.start_btn.clicked.connect(self._on_start)
        actions_layout.addWidget(self.start_btn)
        self.stop_btn = QPushButton("⏹  Stop")
        self.stop_btn.setObjectName("dangerButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop)
        actions_layout.addWidget(self.stop_btn)
        self.single_post_btn = QPushButton("📌  Download Post(s) by ID...")
        self.single_post_btn.clicked.connect(self._on_single_post)
        actions_layout.addWidget(self.single_post_btn)
        left_layout.addWidget(actions_group)

        # Tools
        tools_group = QGroupBox("Tools")
        tools_layout = QVBoxLayout(tools_group)
        self.status_btn = QPushButton("📊  View Database Status")
        self.status_btn.clicked.connect(self._on_status)
        tools_layout.addWidget(self.status_btn)
        self.rebuild_btn = QPushButton("🔨  Rebuild Database")
        self.rebuild_btn.clicked.connect(self._on_rebuild)
        tools_layout.addWidget(self.rebuild_btn)
        left_layout.addWidget(tools_group)
        left_layout.addStretch()

        return left

    # ── FILTERS HELPERS ────────────────────────────────────────────

    def _clear_dates(self):
        """Reset date range to 'Any'."""
        self.date_from.setDate(self.date_from.minimumDate())
        self.date_to.setDate(self.date_to.maximumDate())

    def _get_date_filter(self) -> dict:
        """Return date filter dict for the worker."""
        from datetime import datetime
        result = {}
        if self.date_from.date() != self.date_from.minimumDate():
            result["from"] = self.date_from.date().toPython()
        if self.date_to.date() != self.date_to.maximumDate():
            result["to"] = self.date_to.date().toPython()
        return result

    # ── PROFILE PERSISTENCE ────────────────────────────────────────

    def _restore_last_profile(self):
        """Restore the last used profile from global config."""
        last_profile = self.cfg._data.get("archiver_last_profile", "")
        if last_profile:
            index = self.profile_combo.findText(last_profile)
            if index >= 0:
                self.profile_combo.blockSignals(True)
                self.profile_combo.setCurrentIndex(index)
                self.profile_combo.blockSignals(False)
                self._update_output_label()

    def _save_last_profile(self, profile_name: str):
        """Save the currently selected profile to global config."""
        if profile_name:
            self.cfg._data["archiver_last_profile"] = profile_name
            self.cfg.save()

    # ── SUB-MODULE REGISTRATION ────────────────────────────────────

    def add_sub_tab(self, name: str, widget: QWidget, label: str, position: int = 99):
        self._sub_tabs.append((position, name, widget, label))
        self._sub_tabs.sort(key=lambda x: x[0])
        self.tab_widget.clear()
        for pos, name, w, lbl in self._sub_tabs:
            self.tab_widget.addTab(w, lbl)

    def get_selected_post_id(self) -> str:
        """Get the currently selected post ID from the gallery."""
        for _, name, widget, _ in self._sub_tabs:
            if name == "gallery" and hasattr(widget, "get_selected_post_id"):
                return widget.get_selected_post_id()
        return None

    def on_post_selected(self, post_id: str):
        """Handle post selection from the gallery (passive — no tab switch)."""
        for _, name, widget, _ in self._sub_tabs:
            if name == "reblog_web" and hasattr(widget, "load_post"):
                widget.load_post(post_id)

    def jump_to_reblog_web(self, post_id: str):
        """
        Select a post AND switch to the Reblog Web tab. Used by the
        Gallery's right-click 'View Reblog Web' context menu action —
        deliberately separate from on_post_selected() so plain clicks in
        the Gallery never yank focus away from what you're browsing.
        """
        for _, name, widget, _ in self._sub_tabs:
            if name == "reblog_web" and hasattr(widget, "load_post"):
                widget.load_post(post_id)
                self.tab_widget.setCurrentWidget(widget)
                return

    def _load_sub_modules(self):
        import importlib
        import pkgutil

        submodules_path = Path(__file__).parent / "submodules"
        if not submodules_path.exists():
            return

        for module_info in pkgutil.iter_modules([str(submodules_path)]):
            try:
                mod = importlib.import_module(
                    f"modules.archiver.submodules.{module_info.name}"
                )
                if hasattr(mod, "register"):
                    widget = mod.register(self)
                    if widget and hasattr(widget, "set_archiver"):
                        widget.set_archiver(self)

                    # ── Connect gallery signal ───────────────────────────
                    if module_info.name == "gallery" and hasattr(widget, "post_selected"):
                        widget.post_selected.connect(self.on_post_selected)

            except Exception as e:
                print(f"Failed to load sub-module {module_info.name}: {e}")

    # ═══════════════════════════════════════════════════════════════
    # PUBLIC API FOR SUB-MODULES
    # ═══════════════════════════════════════════════════════════════

    def get_current_blog(self) -> str:
        return self.profile_combo.currentText()

    def get_output_dir(self) -> str:
        name = self.profile_combo.currentText()
        profile = self.cfg.get_profile(name)
        if profile:
            return profile.get("output_dir", "")
        return ""

    def log_to_all(self, level: str, message: str):
        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "append_log"):
                widget.append_log(level, message)

    # ═══════════════════════════════════════════════════════════════
    # PROFILE MANAGEMENT
    # ═══════════════════════════════════════════════════════════════

    def _load_profiles(self):
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        for p in self.cfg.profiles:
            name = p.get("name", "")
            if name:
                self.profile_combo.addItem(name)
        self.profile_combo.blockSignals(False)
        if self.profile_combo.count() == 0:
            self.output_label.setText("No profiles — add one below")
        else:
            self._update_output_label()

    def _on_profile_changed(self, name: str):
        self._save_last_profile(name)
        profile = self.cfg.get_profile(name)
        if profile:
            self.output_label.setText(profile.get("output_dir", "Not set"))
        else:
            self.output_label.setText("Not set")

        # ── Force refresh all sub-modules ──────────────────────────
        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "on_profile_changed"):
                widget.on_profile_changed(name)
            if hasattr(widget, "refresh"):
                widget.refresh()

    def _update_output_label(self):
        name = self.profile_combo.currentText()
        profile = self.cfg.get_profile(name)
        if profile:
            self.output_label.setText(profile.get("output_dir", "Not set"))

    def _add_profile(self):
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "Add Profile", "Blog name:")
        if not ok or not name.strip():
            return
        name = name.strip()
        directory = QFileDialog.getExistingDirectory(self, "Select Output Directory", ".")
        if not directory:
            return
        self.cfg.add_profile(name, directory)
        self._load_profiles()
        self.profile_combo.setCurrentText(name)

    def _remove_profile(self):
        name = self.profile_combo.currentText()
        if not name:
            return
        reply = QMessageBox.question(
            self, "Remove Profile",
            f"Remove profile '{name}'? (Files are not deleted)",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.cfg.remove_profile(name)
            self._load_profiles()

    def _browse_output(self):
        directory = QFileDialog.getExistingDirectory(self, "Select Output Directory", ".")
        if directory:
            name = self.profile_combo.currentText()
            if name:
                profile = self.cfg.get_profile(name)
                if profile:
                    profile["output_dir"] = str(Path(directory).resolve())
                    self.cfg.profiles = self.cfg.profiles
                    self.cfg.save()
                    self.output_label.setText(directory)

    # ═══════════════════════════════════════════════════════════════
    # ACTIONS
    # ═══════════════════════════════════════════════════════════════

    def _on_start(self):
        blog = self.profile_combo.currentText()
        output_dir = self.get_output_dir()
        if not blog:
            QMessageBox.warning(self, "Missing Blog", "Add a blog profile first.")
            return
        if not output_dir:
            QMessageBox.warning(self, "Missing Output", "Select an output directory.")
            return

        archiver_settings = {
            "default_limit": self.limit_spin.value(),
            "default_batch_size": self.batch_spin.value(),
            "parallel_downloads": self.parallel_spin.value(),
            "content_type": self.type_combo.currentData(),
        }
        self.cfg.set_module_settings("archiver", archiver_settings)
        self.cfg.save()

        self._set_running(True)

        self.worker = ArchiverWorker(
            blog_name=blog,
            output_dir=output_dir,
            limit=self.limit_spin.value(),
            content_type=self.type_combo.currentData(),
            batch_size=self.batch_spin.value(),
            parallel_count=self.parallel_spin.value(),
            skip_reblogs=self.skip_reblogs_cb.isChecked(),
            tags=self.tags_input.text().strip() or None,
            date_filter=self._get_date_filter(),
        )
        self.worker.log_message.connect(self.log_to_all)
        self.worker.stats_updated.connect(self._update_stats)
        self.worker.progress_range.connect(self._on_fetch_progress)
        self.worker.post_progress.connect(self._on_post_progress)
        self.worker.download_complete.connect(self._on_download_done)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_stop(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.log_to_all("INFO", "Stopping after current post...")

    def _on_single_post(self):
        from PySide6.QtWidgets import QInputDialog
        post_id, ok = QInputDialog.getText(
            self, "Download Post(s)", "Enter post ID(s), comma-separated:"
        )
        if not ok or not post_id.strip():
            return
        blog = self.profile_combo.currentText()
        output_dir = self.get_output_dir()
        if not blog or not output_dir:
            QMessageBox.warning(self, "Missing Info", "Set up a blog profile first.")
            return
        ids = [pid.strip() for pid in post_id.replace(",", " ").split() if pid.strip()]
        if not ids:
            return

        self._set_running(True)

        from .service import ArchiverService

        class SinglePostWorker(QThread):
            log_message = Signal(str, str)
            stats_updated = Signal(dict)
            all_complete = Signal()
            error_occurred = Signal(str)

            def __init__(self, blog_name, output_dir, post_ids):
                super().__init__()
                self.blog_name = blog_name
                self.output_dir = output_dir
                self.post_ids = post_ids
                self._stop = False

            def run(self):
                try:
                    service = ArchiverService(blog_name=self.blog_name, output_dir=self.output_dir)
                    service.reset_counters()
                    service._log_callback = lambda level, msg: self.log_message.emit(level, msg)
                    for pid in self.post_ids:
                        if self._stop:
                            break
                        self.log_message.emit("INFO", f"Processing post: {pid}")
                        service.process_specific_post(pid)
                        self.stats_updated.emit(service.get_stats())
                    service.close()
                    self.all_complete.emit()
                except Exception as e:
                    self.error_occurred.emit(str(e))

            def stop(self):
                self._stop = True

        self.worker = SinglePostWorker(blog, output_dir, ids)
        self.worker.log_message.connect(self.log_to_all)
        self.worker.stats_updated.connect(self._update_stats)
        self.worker.all_complete.connect(self._on_download_done)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_status(self):
        output_dir = self.get_output_dir()
        if not output_dir:
            QMessageBox.warning(self, "No Profile", "Select a blog profile first.")
            return
        db_path = Path(output_dir) / "downloads.db"
        if not db_path.exists():
            QMessageBox.information(self, "No Data", "No database found. Run a download first.")
            return
        db = ArchiverDatabase(db_path)
        status = db.get_status()
        db.close()
        total_bytes = status.get("img_bytes", 0) + status.get("vid_bytes", 0)
        lines = [
            "📊 DATABASE STATUS",
            "=" * 40,
            f"Images: {status.get('total_images', 0)} (from {status.get('img_posts', 0)} posts)",
            f"Videos: {status.get('total_videos', 0)} (from {status.get('vid_posts', 0)} posts)",
            f"Posts processed: {status.get('total_processed', 0)}",
            f"Image size: {status.get('img_bytes', 0)/1024/1024:.1f} MB",
            f"Video size: {status.get('vid_bytes', 0)/1024/1024:.1f} MB",
            f"Total size: {total_bytes/1024/1024:.1f} MB",
            f"Failed: {status.get('failed_count', 0)}",
        ]
        QMessageBox.information(self, f"Status — {self.profile_combo.currentText()}", "\n".join(lines))

    def _on_rebuild(self):
        name = self.profile_combo.currentText()
        output_dir = self.get_output_dir()
        if not name or not output_dir:
            QMessageBox.warning(self, "Missing Info", "Set up a blog profile first.")
            return
        reply = QMessageBox.question(
            self, "Rebuild Database",
            "This will recreate the database from files on disk.\nContinue?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        self._set_running(True)
        self.log_to_all("INFO", "Rebuilding database...")

        from .service import ArchiverService

        class RebuildWorker(QThread):
            log_message = Signal(str, str)
            progress_update = Signal(int, int)
            rebuild_complete = Signal()
            error_occurred = Signal(str)

            def __init__(self, blog_name, output_dir):
                super().__init__()
                self.blog_name = blog_name
                self.output_dir = output_dir
                self._stop = False

            def run(self):
                try:
                    service = ArchiverService(blog_name=self.blog_name, output_dir=self.output_dir)
                    service._log_callback = lambda level, msg: self.log_message.emit(level, msg)
                    service.rebuild_database(
                        progress_callback=lambda cur, tot: self.progress_update.emit(cur, tot),
                        stop_flag=lambda: self._stop,
                    )
                    service.close()
                    self.rebuild_complete.emit()
                except Exception as e:
                    self.error_occurred.emit(str(e))

            def stop(self):
                self._stop = True

        self.worker = RebuildWorker(name, output_dir)
        self.worker.log_message.connect(self.log_to_all)
        self.worker.progress_update.connect(self._on_rebuild_progress)
        self.worker.rebuild_complete.connect(self._on_rebuild_finished)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    # ═══════════════════════════════════════════════════════════════
    # STATS & PROGRESS
    # ═══════════════════════════════════════════════════════════════

    def _update_stats(self, stats: dict):
        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "update_stats"):
                widget.update_stats(stats)

    def _on_fetch_progress(self, current: int, total: int):
        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "set_fetch_progress"):
                widget.set_fetch_progress(current, total)

    def _on_post_progress(self, current: int, total: int):
        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "set_post_progress"):
                widget.set_post_progress(current, total)

    def _on_rebuild_progress(self, current: int, total: int):
        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "set_fetch_progress"):
                widget.set_fetch_progress(current, total)

    def _on_rebuild_finished(self):
        self._set_running(False)
        self.log_to_all("INFO", "Database rebuild complete.")

    def _on_download_done(self):
        self._set_running(False)
        self.log_to_all("INFO", "✅ Download finished.")
        emit("archiver.download_complete", {"blog": self.profile_combo.currentText()})
        
        # ── Force refresh all sub-modules ──────────────────────────
        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "refresh"):
                widget.refresh()

    def _on_error(self, message: str):
        self._set_running(False)
        self.log_to_all("ERROR", message)
        QMessageBox.critical(self, "Error", message)

    # ═══════════════════════════════════════════════════════════════
    # SCHEDULE
    # ═══════════════════════════════════════════════════════════════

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
        self.log_to_all("INFO", f"Scheduled every {self.interval_spin.value()} minutes")

    def _stop_schedule(self):
        if self._schedule_timer:
            self._schedule_timer.stop()
            self._schedule_timer = None
        if hasattr(self, '_countdown_ticker') and self._countdown_ticker:
            self._countdown_ticker.stop()
        self._scheduled = False
        self.countdown_label.setVisible(False)
        self.log_to_all("INFO", "Schedule stopped")

    def _on_interval_changed(self, value: int):
        if self._scheduled:
            self._stop_schedule()
            self._start_schedule()

    def _scheduled_run(self):
        if self.worker and self.worker.isRunning():
            return
        self._on_start()
        self._countdown_seconds = self.interval_spin.value() * 60
        self._update_countdown()

    def _tick_countdown(self):
        self._countdown_seconds -= 1
        if self._countdown_seconds <= 0:
            self._countdown_seconds = self.interval_spin.value() * 60
        self._update_countdown()

    def _update_countdown(self):
        mins = self._countdown_seconds // 60
        secs = self._countdown_seconds % 60
        self.countdown_label.setText(f"Next run in: {mins:02d}m {secs:02d}s")

    # ═══════════════════════════════════════════════════════════════
    # UI STATE
    # ═══════════════════════════════════════════════════════════════

    def _set_running(self, running: bool):
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.single_post_btn.setEnabled(not running)
        self.rebuild_btn.setEnabled(not running)
        self.status_btn.setEnabled(not running)
        self.limit_spin.setEnabled(not running)
        self.batch_spin.setEnabled(not running)
        self.parallel_spin.setEnabled(not running)
        self.type_combo.setEnabled(not running)
        self.skip_reblogs_cb.setEnabled(not running)
        self.tags_input.setEnabled(not running)
        self.date_from.setEnabled(not running)
        self.date_to.setEnabled(not running)

    def showEvent(self, event):
        super().showEvent(event)
        self._load_profiles()
        self._restore_last_profile()

        # ── Force refresh when tab becomes visible ────────────────
        current_profile = self.profile_combo.currentText()
        if current_profile and current_profile != "No profiles — add in Archiver":
            self._on_profile_changed(current_profile)