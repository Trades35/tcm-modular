"""
Archiver UI — container with sub-module tabs.

Left panel: profile selector, download settings, filters, schedule,
actions, tools. Right panel: QTabWidget that sub-modules register into.

Sub-modules are auto-discovered from `modules/archiver/submodules/` via
pkgutil. Each must expose a `register(archiver)` function that calls
`archiver.add_sub_tab(...)`. A broken sub-module logs and skips — one
bad sub-module never takes down the container.
"""

import importlib
import logging
import pkgutil
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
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
from core.paths import app_data_dir
from core.runtime import dev_mode_enabled
from modules.archiver.database import ArchiverDatabase
from modules.archiver.worker import ArchiverWorker, RebuildWorker, SinglePostWorker

logger = logging.getLogger(__name__)

_BUILTIN_SUBMODULES = ("gallery", "log", "reblog_web", "stats", "text", "videos")


class ArchiverWidget(QWidget):
    """Archiver container — hosts sub-module tabs."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self.worker: QThread | None = None  # type: ignore[name-defined]
        self._schedule_timer: QTimer | None = None
        self._countdown_ticker: QTimer | None = None
        self._scheduled = False
        self._countdown_seconds = 0
        self._sub_tabs: list[tuple[int, str, QWidget, str]] = []

        self._setup_ui()
        self._load_profiles()
        self._load_sub_modules()

        # Restore last profile if there was one
        last = self.cfg.get("archiver_last_profile")
        if last:
            idx = self.profile_combo.findText(last)
            if idx >= 0:
                self.profile_combo.blockSignals(True)
                self.profile_combo.setCurrentIndex(idx)
                self.profile_combo.blockSignals(False)
        if dev_mode_enabled() and self.profile_combo.currentText():
            self._on_profile_changed(self.profile_combo.currentText())

    # ═══════════════════════════════════════════════════════════════
    # UI SETUP
    # ═══════════════════════════════════════════════════════════════

    def _setup_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(self._build_controls_panel())
        scroll.setMinimumWidth(280)
        scroll.setMaximumWidth(360)
        scroll.setStyleSheet("QScrollArea { border: none; }")
        layout.addWidget(scroll)

        self.tab_widget = QTabWidget()
        self.tab_widget.setDocumentMode(True)
        layout.addWidget(self.tab_widget, stretch=1)

    def _build_controls_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        layout.addWidget(self._build_profile_group())
        layout.addWidget(self._build_output_group())
        layout.addWidget(self._build_settings_group())
        layout.addWidget(self._build_filters_group())
        layout.addWidget(self._build_schedule_group())
        layout.addWidget(self._build_actions_group())
        layout.addWidget(self._build_tools_group())
        layout.addStretch()

        return panel

    def _build_profile_group(self) -> QGroupBox:
        group = QGroupBox("Blog Profile")
        layout = QFormLayout(group)

        self.profile_combo = QComboBox()
        self.profile_combo.setMinimumWidth(180)
        self.profile_combo.currentTextChanged.connect(self._on_profile_changed)
        layout.addRow("Blog:", self.profile_combo)

        btns = QHBoxLayout()
        self.add_profile_btn = QPushButton("+ Add")
        self.add_profile_btn.clicked.connect(self._add_profile)
        btns.addWidget(self.add_profile_btn)
        self.remove_profile_btn = QPushButton("- Remove")
        self.remove_profile_btn.clicked.connect(self._remove_profile)
        btns.addWidget(self.remove_profile_btn)
        layout.addRow("", btns)

        return group

    def _build_output_group(self) -> QGroupBox:
        group = QGroupBox("Output Directory")
        layout = QVBoxLayout(group)

        row = QHBoxLayout()
        self.output_label = QLabel("Not set")
        self.output_label.setWordWrap(True)
        self.output_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        row.addWidget(self.output_label, stretch=1)

        self.browse_output_btn = QPushButton("...")
        self.browse_output_btn.setFixedWidth(40)
        self.browse_output_btn.clicked.connect(self._browse_output)
        row.addWidget(self.browse_output_btn)
        layout.addLayout(row)

        return group

    def _build_settings_group(self) -> QGroupBox:
        group = QGroupBox("Download Settings")
        layout = QFormLayout(group)

        arc = self.cfg.get_module_settings(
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
        self.limit_spin.setValue(arc.get("default_limit", 1000))
        self.limit_spin.setSingleStep(100)
        layout.addRow("Post limit:", self.limit_spin)

        self.batch_spin = QSpinBox()
        self.batch_spin.setRange(1, 20)
        self.batch_spin.setValue(arc.get("default_batch_size", 20))
        layout.addRow("Batch size:", self.batch_spin)

        self.parallel_spin = QSpinBox()
        self.parallel_spin.setRange(1, 8)
        self.parallel_spin.setValue(arc.get("parallel_downloads", 4))
        layout.addRow("Parallel:", self.parallel_spin)

        self.type_combo = QComboBox()
        self.type_combo.addItem("All types", "all")
        self.type_combo.addItem("Photos only", "photo")
        self.type_combo.addItem("Videos only", "video")
        current = arc.get("content_type", "all")
        for i in range(self.type_combo.count()):
            if self.type_combo.itemData(i) == current:
                self.type_combo.setCurrentIndex(i)
                break
        layout.addRow("Content:", self.type_combo)

        return group

    def _build_filters_group(self) -> QGroupBox:
        group = QGroupBox("Filters")
        layout = QVBoxLayout(group)

        self.skip_reblogs_cb = QCheckBox("Skip reblogged posts")
        self.skip_reblogs_cb.setToolTip("Only download posts original to this blog")
        layout.addWidget(self.skip_reblogs_cb)

        tags_row = QHBoxLayout()
        tags_row.addWidget(QLabel("Tags:"))
        self.tags_input = QLineEdit()
        self.tags_input.setPlaceholderText("e.g. lux-style, selfie")
        tags_row.addWidget(self.tags_input)
        layout.addLayout(tags_row)

        date_row = QHBoxLayout()
        date_row.addWidget(QLabel("From:"))
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setSpecialValueText("Any")
        self.date_from.setDate(self.date_from.minimumDate())
        date_row.addWidget(self.date_from)

        date_row.addWidget(QLabel("To:"))
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setSpecialValueText("Any")
        self.date_to.setDate(self.date_to.maximumDate())
        date_row.addWidget(self.date_to)
        layout.addLayout(date_row)

        clear_dates = QPushButton("Clear Date Range")
        clear_dates.clicked.connect(self._clear_dates)
        layout.addWidget(clear_dates)

        return group

    def _build_schedule_group(self) -> QGroupBox:
        group = QGroupBox("Schedule")
        layout = QVBoxLayout(group)

        self.schedule_cb = QCheckBox("Enable scheduled runs")
        self.schedule_cb.toggled.connect(self._on_schedule_toggled)
        layout.addWidget(self.schedule_cb)

        interval_row = QHBoxLayout()
        interval_row.addWidget(QLabel("Interval (min):"))
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(5, 1440)
        self.interval_spin.setValue(60)
        self.interval_spin.setEnabled(False)
        self.schedule_cb.toggled.connect(self.interval_spin.setEnabled)
        self.interval_spin.valueChanged.connect(self._on_interval_changed)
        interval_row.addWidget(self.interval_spin)
        layout.addLayout(interval_row)

        self.countdown_label = QLabel("")
        self.countdown_label.setStyleSheet("color: #f9e2af; font-size: 12px;")
        self.countdown_label.setVisible(False)
        layout.addWidget(self.countdown_label)

        return group

    def _build_actions_group(self) -> QGroupBox:
        group = QGroupBox("Actions")
        layout = QVBoxLayout(group)

        self.start_btn = QPushButton("▶  Start Download")
        self.start_btn.setObjectName("primaryButton")
        self.start_btn.clicked.connect(self._on_start)
        layout.addWidget(self.start_btn)

        self.stop_btn = QPushButton("⏹  Stop")
        self.stop_btn.setObjectName("dangerButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop)
        layout.addWidget(self.stop_btn)

        self.single_post_btn = QPushButton("📌  Download Post(s) by ID...")
        self.single_post_btn.clicked.connect(self._on_single_post)
        layout.addWidget(self.single_post_btn)

        return group

    def _build_tools_group(self) -> QGroupBox:
        group = QGroupBox("Tools")
        layout = QVBoxLayout(group)

        self.status_btn = QPushButton("📊  View Database Status")
        self.status_btn.clicked.connect(self._on_status)
        layout.addWidget(self.status_btn)

        self.rebuild_btn = QPushButton("🔨  Rebuild Database")
        self.rebuild_btn.clicked.connect(self._on_rebuild)
        layout.addWidget(self.rebuild_btn)

        return group

    # ═══════════════════════════════════════════════════════════════
    # SUB-MODULE REGISTRATION
    # ═══════════════════════════════════════════════════════════════

    def add_sub_tab(self, name: str, widget: QWidget, label: str, position: int = 99) -> None:
        self._sub_tabs.append((position, name, widget, label))
        self._sub_tabs.sort(key=lambda x: x[0])
        self.tab_widget.clear()
        for _, _, w, lbl in self._sub_tabs:
            self.tab_widget.addTab(w, lbl)

    def _load_sub_modules(self) -> None:
        if getattr(sys, "frozen", False):
            submodule_names = _BUILTIN_SUBMODULES
        else:
            sub_path = Path(__file__).parent / "submodules"
            if not sub_path.exists():
                return
            submodule_names = tuple(
                info.name for info in pkgutil.iter_modules([str(sub_path)])
            )

        for submodule_name in submodule_names:
            try:
                mod = importlib.import_module(
                    f"modules.archiver.submodules.{submodule_name}"
                )
            except Exception:
                logger.exception("Failed to import submodule %r", submodule_name)
                continue

            register = getattr(mod, "register", None)
            if not callable(register):
                logger.warning(
                    "Submodule %r has no register() — skipping", submodule_name
                )
                continue

            try:
                widget = register(self)
                if widget is not None and hasattr(widget, "set_archiver"):
                    widget.set_archiver(self)
            except Exception:
                logger.exception("Submodule %r register() failed", submodule_name)

    # ═══════════════════════════════════════════════════════════════
    # PUBLIC API FOR SUB-MODULES
    # ═══════════════════════════════════════════════════════════════

    def get_current_blog(self) -> str:
        return self.profile_combo.currentText()

    def get_output_dir(self) -> str:
        name = self.profile_combo.currentText()
        if dev_mode_enabled():
            return str(app_data_dir() / "dev_sandbox" / "archive")
        profile = self.cfg.get_profile(name)
        return profile.get("output_dir", "") if profile else ""

    def log_to_all(self, level: str, message: str) -> None:
        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "append_log"):
                widget.append_log(level, message)

    # ═══════════════════════════════════════════════════════════════
    # PROFILE MANAGEMENT
    # ═══════════════════════════════════════════════════════════════

    def _load_profiles(self) -> None:
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        profiles = self.cfg.profiles
        if dev_mode_enabled():
            sandbox = app_data_dir() / "dev_sandbox" / "archive"
            sandbox.mkdir(parents=True, exist_ok=True)
            for folder in ("images", "videos", "text"):
                (sandbox / folder).mkdir(exist_ok=True)
            self.add_profile_btn.setEnabled(False)
            self.remove_profile_btn.setEnabled(False)
            self.browse_output_btn.setEnabled(False)
        for p in profiles:
            name = p.get("name", "")
            if name:
                self.profile_combo.addItem(name)
        self.profile_combo.blockSignals(False)

        if self.profile_combo.count() == 0:
            self.output_label.setText("No profiles — add one below")
        else:
            self._update_output_label()

    def _on_profile_changed(self, name: str) -> None:
        if name:
            self.cfg.set("archiver_last_profile", name)
            self.cfg.save()
        self._update_output_label()

        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "on_profile_changed"):
                widget.on_profile_changed(name)

    def _update_output_label(self) -> None:
        if dev_mode_enabled():
            self.output_label.setText(f"DEV SANDBOX — {app_data_dir() / 'dev_sandbox' / 'archive'}")
            return
        name = self.profile_combo.currentText()
        profile = self.cfg.get_profile(name) if name else None
        self.output_label.setText(profile.get("output_dir", "Not set") if profile else "Not set")

    def _add_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "Add Profile", "Blog name:")
        if not ok or not name.strip():
            return
        name = name.strip()
        directory = QFileDialog.getExistingDirectory(self, "Select Output Directory", ".")
        if not directory:
            return
        self.cfg.add_profile(name, directory)
        self._load_profiles()
        idx = self.profile_combo.findText(name)
        if idx >= 0:
            self.profile_combo.setCurrentIndex(idx)

    def _remove_profile(self) -> None:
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

    def _browse_output(self) -> None:
        name = self.profile_combo.currentText()
        if not name:
            return
        directory = QFileDialog.getExistingDirectory(self, "Select Output Directory", ".")
        if not directory:
            return
        profile = self.cfg.get_profile(name)
        if not profile:
            return
        profile["output_dir"] = str(Path(directory).resolve())
        self.cfg.set("profiles", self.cfg.profiles)
        self.cfg.save()
        self.output_label.setText(directory)
        self._on_profile_changed(name)

    # ═══════════════════════════════════════════════════════════════
    # FILTERS
    # ═══════════════════════════════════════════════════════════════

    def _clear_dates(self) -> None:
        self.date_from.setDate(self.date_from.minimumDate())
        self.date_to.setDate(self.date_to.maximumDate())

    def _get_date_filter(self) -> dict:
        result: dict = {}
        if self.date_from.date() != self.date_from.minimumDate():
            result["from"] = self.date_from.date().toPython()
        if self.date_to.date() != self.date_to.maximumDate():
            result["to"] = self.date_to.date().toPython()
        return result

    # ═══════════════════════════════════════════════════════════════
    # ACTIONS
    # ═══════════════════════════════════════════════════════════════

    def _on_start(self) -> None:
        blog = self.profile_combo.currentText()
        output_dir = self.get_output_dir()
        if not blog:
            QMessageBox.warning(self, "Missing Blog", "Add a blog profile first.")
            return
        if not output_dir:
            QMessageBox.warning(self, "Missing Output", "Select an output directory.")
            return

        self.cfg.set_module_settings("archiver", {
            "default_limit": self.limit_spin.value(),
            "default_batch_size": self.batch_spin.value(),
            "parallel_downloads": self.parallel_spin.value(),
            "content_type": self.type_combo.currentData(),
        })
        self.cfg.save()

        self._set_running(True)

        worker = ArchiverWorker(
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
        worker.log_message.connect(self.log_to_all)
        worker.stats_updated.connect(self._update_stats)
        worker.progress_range.connect(self._on_fetch_progress)
        worker.post_progress.connect(self._on_post_progress)
        worker.download_complete.connect(self._on_done)
        worker.error_occurred.connect(self._on_error)
        self.worker = worker
        worker.start()

    def _on_stop(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.log_to_all("INFO", "Stopping after current post...")

    def _on_single_post(self) -> None:
        blog = self.profile_combo.currentText()
        output_dir = self.get_output_dir()
        if not blog or not output_dir:
            QMessageBox.warning(self, "Missing Info", "Set up a blog profile first.")
            return

        text, ok = QInputDialog.getText(
            self, "Download Post(s)", "Enter post ID(s), comma-separated:"
        )
        if not ok or not text.strip():
            return

        ids = [p.strip() for p in text.replace(",", " ").split() if p.strip()]
        if not ids:
            return

        self._set_running(True)
        worker = SinglePostWorker(blog, output_dir, ids)
        worker.log_message.connect(self.log_to_all)
        worker.stats_updated.connect(self._update_stats)
        worker.download_complete.connect(self._on_done)
        worker.error_occurred.connect(self._on_error)
        self.worker = worker
        worker.start()

    def _on_status(self) -> None:
        output_dir = self.get_output_dir()
        if not output_dir:
            QMessageBox.warning(self, "No Profile", "Select a blog profile first.")
            return
        db_path = Path(output_dir) / "downloads.db"
        if not db_path.exists():
            QMessageBox.information(self, "No Data", "No database found. Run a download first.")
            return

        with ArchiverDatabase(db_path) as db:
            status = db.get_status()

        total_bytes = status.get("img_bytes", 0) + status.get("vid_bytes", 0)
        lines = [
            "📊 DATABASE STATUS",
            "=" * 40,
            f"Images: {status.get('total_images', 0)} (from {status.get('img_posts', 0)} posts)",
            f"Videos: {status.get('total_videos', 0)} (from {status.get('vid_posts', 0)} posts)",
            f"Posts processed: {status.get('total_processed', 0)}",
            f"Image size: {status.get('img_bytes', 0) / 1024 / 1024:.1f} MB",
            f"Video size: {status.get('vid_bytes', 0) / 1024 / 1024:.1f} MB",
            f"Total size: {total_bytes / 1024 / 1024:.1f} MB",
            f"Failed: {status.get('failed_count', 0)}",
        ]
        QMessageBox.information(self, f"Status — {self.profile_combo.currentText()}", "\n".join(lines))

    def _on_rebuild(self) -> None:
        blog = self.profile_combo.currentText()
        output_dir = self.get_output_dir()
        if not blog or not output_dir:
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
        worker = RebuildWorker(blog, output_dir)
        worker.log_message.connect(self.log_to_all)
        worker.progress_update.connect(self._on_fetch_progress)
        worker.download_complete.connect(self._on_done)
        worker.error_occurred.connect(self._on_error)
        self.worker = worker
        worker.start()

    # ═══════════════════════════════════════════════════════════════
    # PROGRESS / STATS ROUTING
    # ═══════════════════════════════════════════════════════════════

    def _update_stats(self, stats: dict) -> None:
        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "update_stats"):
                widget.update_stats(stats)

    def _on_fetch_progress(self, current: int, total: int) -> None:
        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "set_fetch_progress"):
                widget.set_fetch_progress(current, total)

    def _on_post_progress(self, current: int, total: int) -> None:
        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "set_post_progress"):
                widget.set_post_progress(current, total)

    def _on_done(self) -> None:
        self._set_running(False)
        self.log_to_all("INFO", "✅ Operation complete.")
        emit("archiver.download_complete", {"blog": self.profile_combo.currentText()})
        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "refresh"):
                widget.refresh()

    def _on_error(self, message: str) -> None:
        self._set_running(False)
        self.log_to_all("ERROR", message)
        QMessageBox.critical(self, "Error", message)

    # ═══════════════════════════════════════════════════════════════
    # SCHEDULE
    # ═══════════════════════════════════════════════════════════════

    def _on_schedule_toggled(self, checked: bool) -> None:
        if checked:
            self._start_schedule()
        else:
            self._stop_schedule()

    def _start_schedule(self) -> None:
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

    def _stop_schedule(self) -> None:
        if self._schedule_timer:
            self._schedule_timer.stop()
            self._schedule_timer = None
        if self._countdown_ticker:
            self._countdown_ticker.stop()
        self._scheduled = False
        self.countdown_label.setVisible(False)
        self.log_to_all("INFO", "Schedule stopped")

    def _on_interval_changed(self, _value: int) -> None:
        if self._scheduled:
            self._stop_schedule()
            self._start_schedule()

    def _scheduled_run(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        self._on_start()
        self._countdown_seconds = self.interval_spin.value() * 60
        self._update_countdown()

    def _tick_countdown(self) -> None:
        self._countdown_seconds -= 1
        if self._countdown_seconds <= 0:
            self._countdown_seconds = self.interval_spin.value() * 60
        self._update_countdown()

    def _update_countdown(self) -> None:
        mins = self._countdown_seconds // 60
        secs = self._countdown_seconds % 60
        self.countdown_label.setText(f"Next run in: {mins:02d}m {secs:02d}s")

    # ═══════════════════════════════════════════════════════════════
    # UI STATE
    # ═══════════════════════════════════════════════════════════════

    def _set_running(self, running: bool) -> None:
        for w in (
            self.start_btn, self.single_post_btn, self.rebuild_btn,
            self.status_btn, self.limit_spin, self.batch_spin,
            self.parallel_spin, self.type_combo, self.skip_reblogs_cb,
            self.tags_input, self.date_from, self.date_to,
        ):
            w.setEnabled(not running)
        self.stop_btn.setEnabled(running)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._load_profiles()
        current = self.profile_combo.currentText()
        if current:
            self._on_profile_changed(current)
