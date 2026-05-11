"""
Archiver UI — full downloader interface with blog profiles, post-by-ID, rebuild, database status.
"""

import logging
import os
import platform
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.config import get_config
from core.events import emit
from .worker import ArchiverWorker
from .service import ArchiverService

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════
# DIALOGS (self-contained, no external dependency needed)
# ═══════════════════════════════════════════════════════════════════

class PostIdDialog(QDialog):
    """Dialog for entering post IDs (comma-separated)."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Download Specific Posts")
        self.setMinimumSize(450, 250)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Enter one or more post IDs, separated by commas or newlines:"))
        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlaceholderText("e.g.\n123456789\n987654321\n555123456")
        layout.addWidget(self.text_edit)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_post_ids(self) -> list:
        raw = self.text_edit.toPlainText()
        return [p.strip() for p in raw.replace(",", " ").split() if p.strip()]


class StatusDialog(QDialog):
    """Dialog showing database status."""
    def __init__(self, status: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Database Status")
        self.setMinimumSize(400, 350)
        layout = QVBoxLayout(self)
        if "error" in status:
            layout.addWidget(QLabel(f"❌ {status['error']}"))
            return
        total_bytes = status.get("img_bytes", 0) + status.get("vid_bytes", 0)
        lines = [
            "📊 DOWNLOAD DATABASE STATUS", "=" * 40,
            f"Images downloaded:    {status.get('total_images', 0)}  (from {status.get('img_posts', 0)} posts)",
            f"Videos downloaded:    {status.get('total_videos', 0)}  (from {status.get('vid_posts', 0)} posts)",
            f"Posts processed:      {status.get('total_processed', 0)}",
            f"Image size:           {status.get('img_bytes', 0)/1024/1024:.1f} MB",
            f"Video size:           {status.get('vid_bytes', 0)/1024/1024:.1f} MB",
            f"Total size:           {total_bytes/1024/1024:.1f} MB",
            f"Failed downloads:     {status.get('failed_count', 0)}",
        ]
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText("\n".join(lines))
        layout.addWidget(text)
        layout.addWidget(QDialogButtonBox(QDialogButtonBox.Ok, accepted=self.accept))


# ═══════════════════════════════════════════════════════════════════
# ARCHIVER WIDGET
# ═══════════════════════════════════════════════════════════════════

class ArchiverWidget(QWidget):
    """Full archiver interface with settings, stats, log, profiles, rebuild, post-by-ID."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self.download_worker = None
        self.rebuild_worker = None
        self.single_worker = None
        self.schedule_timer = None
        self._countdown_timer = None
        self.scheduled = False
        self._schedule_start_time = 0
        self._schedule_interval = 3600
        self._profiles = []

        self._setup_ui()
        self._load_settings()

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # ── Left: Settings ──────────────────────────────────────
        self.settings_panel = self._build_settings_panel()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.settings_panel)
        scroll.setMinimumWidth(280)
        scroll.setMaximumWidth(340)
        layout.addWidget(scroll, stretch=0)

        # ── Right: Stats + Tabs ─────────────────────────────────
        right = QVBoxLayout()
        right.setSpacing(8)

        self.stats_panel = self._build_stats_panel()
        right.addWidget(self.stats_panel, stretch=0)

        self.tab_widget = QTabWidget()
        self.tab_widget.setStyleSheet(
            "QTabWidget::pane { border: 1px solid #45475a; border-radius: 6px; background-color: #11111b; }"
            "QTabBar::tab { background-color: #313244; color: #cdd6f4; padding: 6px 14px; "
            "border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px; }"
            "QTabBar::tab:selected { background-color: #11111b; color: #cba6f7; }"
        )

        self.log_panel = self._build_log_panel()
        self.tab_widget.addTab(self.log_panel, "📝 Log")

        for label, icon in [("🖼️ Gallery", "📸"), ("🎬 Videos", "🎬"), ("📄 Text", "📄"), ("📊 Stats", "📊")]:
            placeholder = QLabel(f"{icon} Coming soon.")
            placeholder.setAlignment(Qt.AlignCenter)
            placeholder.setStyleSheet("color: #6c7086; font-size: 14px; background-color: #11111b;")
            self.tab_widget.addTab(placeholder, label)

        right.addWidget(self.tab_widget, stretch=1)
        layout.addLayout(right, stretch=1)

    # ═══════════════════════════════════════════════════════════════
    # SETTINGS PANEL
    # ═══════════════════════════════════════════════════════════════

    def _build_settings_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # ── Blog Profiles ───────────────────────────────────────
        profile_group = QGroupBox("Blog Profiles")
        profile_layout = QVBoxLayout(profile_group)
        dropdown_row = QHBoxLayout()

        self.profile_combo = QComboBox()
        self.profile_combo.setMinimumWidth(140)
        self.profile_combo.currentIndexChanged.connect(self._on_profile_selected)
        dropdown_row.addWidget(self.profile_combo, stretch=1)

        add_btn = QPushButton("+")
        add_btn.setFixedWidth(36)
        add_btn.clicked.connect(self._on_add_profile)
        dropdown_row.addWidget(add_btn)

        self.remove_profile_btn = QPushButton("✕")
        self.remove_profile_btn.setFixedWidth(36)
        self.remove_profile_btn.clicked.connect(self._on_remove_profile)
        dropdown_row.addWidget(self.remove_profile_btn)

        profile_layout.addLayout(dropdown_row)
        layout.addWidget(profile_group)

        # ── Blog Settings ───────────────────────────────────────
        blog_group = QGroupBox("Blog Settings")
        blog_layout = QFormLayout(blog_group)

        self.blog_input = QLineEdit()
        self.blog_input.setPlaceholderText("e.g. luxdollhouse")
        blog_layout.addRow("Blog name:", self.blog_input)

        self.output_input = QLineEdit()
        self.output_input.setPlaceholderText("e.g. tumblr_smart")
        browse_btn = QPushButton("...")
        browse_btn.setFixedWidth(40)
        browse_btn.clicked.connect(lambda: self._browse_folder(self.output_input))
        output_row = QHBoxLayout()
        output_row.addWidget(self.output_input)
        output_row.addWidget(browse_btn)
        blog_layout.addRow("Output dir:", output_row)

        layout.addWidget(blog_group)

        # ── Download Settings ───────────────────────────────────
        dl_group = QGroupBox("Download Settings")
        dl_layout = QFormLayout(dl_group)

        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(1, 999999)
        self.limit_spin.setValue(self.cfg.download_limit)
        dl_layout.addRow("Post limit:", self.limit_spin)

        self.batch_spin = QSpinBox()
        self.batch_spin.setRange(1, 20)
        self.batch_spin.setValue(self.cfg.batch_size)
        dl_layout.addRow("Batch size:", self.batch_spin)

        self.parallel_spin = QSpinBox()
        self.parallel_spin.setRange(1, 8)
        self.parallel_spin.setValue(self.cfg.parallel_count)
        dl_layout.addRow("Parallel downloads:", self.parallel_spin)

        self.type_combo = QComboBox()
        self.type_combo.addItem("All types", "all")
        self.type_combo.addItem("Photos only", "photo")
        self.type_combo.addItem("Videos only", "video")
        dl_layout.addRow("Content type:", self.type_combo)

        layout.addWidget(dl_group)

        # ── Schedule ────────────────────────────────────────────
        sched_group = QGroupBox("Schedule")
        sched_layout = QVBoxLayout(sched_group)

        self.schedule_cb = QCheckBox("Enable scheduled runs")
        self.schedule_cb.toggled.connect(self._on_schedule_toggled)
        sched_layout.addWidget(self.schedule_cb)

        interval_row = QHBoxLayout()
        interval_row.addWidget(QLabel("Interval (minutes):"))
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(5, 1440)
        self.interval_spin.setValue(60)
        self.interval_spin.setEnabled(False)
        interval_row.addWidget(self.interval_spin)
        sched_layout.addLayout(interval_row)

        self.schedule_countdown = QLabel("Next run: --:--")
        self.schedule_countdown.setStyleSheet("color: #a6e3a1; font-size: 12px; font-family: monospace;")
        self.schedule_countdown.setVisible(False)
        sched_layout.addWidget(self.schedule_countdown)

        self.schedule_cb.toggled.connect(self.interval_spin.setEnabled)
        self.schedule_cb.toggled.connect(self.schedule_countdown.setVisible)
        layout.addWidget(sched_group)

        # ── Actions ─────────────────────────────────────────────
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

        self.status_btn = QPushButton("📊  View Database Status")
        self.status_btn.clicked.connect(self._on_status)
        actions_layout.addWidget(self.status_btn)

        self.rebuild_btn = QPushButton("🔨  Rebuild Database")
        self.rebuild_btn.clicked.connect(self._on_rebuild)
        actions_layout.addWidget(self.rebuild_btn)

        layout.addWidget(actions_group)
        layout.addStretch()
        return panel

    # ═══════════════════════════════════════════════════════════════
    # PROFILE MANAGEMENT
    # ═══════════════════════════════════════════════════════════════

    def _on_profile_selected(self, index: int):
        if 0 <= index < len(self._profiles):
            p = self._profiles[index]
            self.blog_input.setText(p.get("name", ""))
            self.output_input.setText(p.get("output", ""))
            self.remove_profile_btn.setEnabled(len(self._profiles) > 1)

    def _on_add_profile(self):
        name, ok = QInputDialog.getText(self, "Add Profile", "Blog name:")
        if not ok or not name.strip():
            return
        output, ok = QInputDialog.getText(self, "Add Profile", "Download path:", text=str(Path.home() / "Tumblr" / name.strip()))
        if not ok:
            return
        profile = {"name": name.strip(), "output": output.strip() or str(Path.home() / "Tumblr" / name.strip())}
        self._profiles.append(profile)
        self.profile_combo.addItem(profile["name"])
        self.profile_combo.setCurrentIndex(len(self._profiles) - 1)
        self.remove_profile_btn.setEnabled(True)
        self._save_profiles()

    def _on_remove_profile(self):
        if len(self._profiles) <= 1:
            QMessageBox.warning(self, "Cannot Remove", "Need at least one profile.")
            return
        idx = self.profile_combo.currentIndex()
        if 0 <= idx < len(self._profiles):
            self._profiles.pop(idx)
            self.profile_combo.removeItem(idx)
            self.remove_profile_btn.setEnabled(len(self._profiles) > 1)
            self._save_profiles()

    def _save_profiles(self):
        self.cfg.profiles = self._profiles
        self.cfg.save()

    # ═══════════════════════════════════════════════════════════════
    # STATS PANEL
    # ═══════════════════════════════════════════════════════════════

    def _build_stats_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        post_group = QGroupBox("Progress")
        post_layout = QVBoxLayout(post_group)
        self.post_progress = QProgressBar()
        self.post_progress.setFormat("Ready")
        self.post_progress.setMinimum(0)
        self.post_progress.setMaximum(1)
        self.post_progress.setValue(0)
        post_layout.addWidget(self.post_progress)
        layout.addWidget(post_group)

        stats_group = QGroupBox("Statistics")
        stats_layout = QFormLayout(stats_group)
        self.stat_labels = {}
        for key, display in [
            ("posts_processed", "Posts processed:"),
            ("text_saved", "Text files saved:"),
            ("images_downloaded", "Images downloaded:"),
            ("images_skipped", "Images skipped:"),
            ("videos_downloaded", "Videos downloaded:"),
            ("errors", "Errors:"),
        ]:
            label = QLabel("0")
            stats_layout.addRow(QLabel(display), label)
            self.stat_labels[key] = label
        layout.addWidget(stats_group)
        layout.addStretch()
        return panel

    # ═══════════════════════════════════════════════════════════════
    # LOG PANEL
    # ═══════════════════════════════════════════════════════════════

    def _build_log_panel(self) -> QWidget:
        from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        self.log_edit = QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        self.log_edit.setMaximumBlockCount(5000)
        layout.addWidget(self.log_edit)
        return panel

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

    # ═══════════════════════════════════════════════════════════════
    # HELPERS
    # ═══════════════════════════════════════════════════════════════

    def _browse_folder(self, line_edit):
        directory = QFileDialog.getExistingDirectory(self, "Select Directory", line_edit.text() or ".")
        if directory:
            line_edit.setText(directory)

    def _load_settings(self):
        profiles = self.cfg.profiles
        if not profiles:
            profiles = [{"name": "", "output": "tumblr_smart"}]
        self._profiles = profiles.copy()
        self.profile_combo.clear()
        for p in self._profiles:
            self.profile_combo.addItem(p["name"] or "(unnamed)")
        idx = self.cfg.active_profile_index
        if 0 <= idx < len(self._profiles):
            self.profile_combo.setCurrentIndex(idx)
        self.blog_input.setText(self._profiles[idx].get("name", ""))
        self.output_input.setText(self._profiles[idx].get("output", "tumblr_smart"))
        self.remove_profile_btn.setEnabled(len(self._profiles) > 1)

    def _save_settings(self):
        if 0 <= self.profile_combo.currentIndex() < len(self._profiles):
            self._profiles[self.profile_combo.currentIndex()] = {
                "name": self.blog_input.text().strip(),
                "output": self.output_input.text().strip() or "tumblr_smart",
            }
        self.cfg.profiles = self._profiles
        self.cfg.global_settings = {
            "limit": self.limit_spin.value(),
            "batch": self.batch_spin.value(),
            "parallel_count": self.parallel_spin.value(),
            "content_type": self.type_combo.currentData(),
            "schedule_enabled": self.schedule_cb.isChecked(),
            "schedule_interval": self.interval_spin.value(),
        }
        self.cfg.save()

    def _update_stats(self, stats: dict):
        for key, label in self.stat_labels.items():
            label.setText(str(stats.get(key, 0)))

    def _update_post_progress(self, current: int, total: int):
        self.post_progress.setMaximum(max(total, 1))
        self.post_progress.setValue(current)
        self.post_progress.setFormat(f"Post {current} of {total} (%p%)")

    def _update_fetch_progress(self, current: int, total: int):
        self.post_progress.setMaximum(max(total, 1))
        self.post_progress.setValue(current)
        self.post_progress.setFormat(f"Fetching: {current} of {total} posts (%p%)")

    def _set_running(self, running: bool):
        for btn in [self.start_btn, self.single_post_btn, self.status_btn, self.rebuild_btn]:
            btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.blog_input.setEnabled(not running)
        self.output_input.setEnabled(not running)
        self.profile_combo.setEnabled(not running)

    # ═══════════════════════════════════════════════════════════════
    # START / STOP / SINGLE POST / STATUS / REBUILD
    # ═══════════════════════════════════════════════════════════════

    def _on_start(self):
        blog = self.blog_input.text().strip()
        if not blog:
            QMessageBox.warning(self, "Missing Blog", "Enter a blog name.")
            return
        self._save_settings()
        self.post_progress.setMaximum(1)
        self.post_progress.setValue(0)
        self.post_progress.setFormat("Starting...")
        for label in self.stat_labels.values():
            label.setText("0")
        self.log_edit.clear()

        output = self.output_input.text().strip() or "tumblr_smart"

        self.download_worker = ArchiverWorker(blog_name=blog, output_dir=output)
        self.download_worker.log_message.connect(self._append_log)
        self.download_worker.stats_updated.connect(self._update_stats)
        self.download_worker.progress_range.connect(self._update_fetch_progress)
        self.download_worker.post_progress.connect(self._update_post_progress)
        self.download_worker.download_complete.connect(self._on_download_done)
        self.download_worker.error_occurred.connect(lambda msg: QMessageBox.critical(self, "Error", msg))
        self.download_worker.start()
        self._set_running(True)

    def _on_stop(self):
        if self.download_worker and self.download_worker.isRunning():
            self.download_worker.stop()
        if self.rebuild_worker and self.rebuild_worker.isRunning():
            self.rebuild_worker.stop()
        if self.single_worker and self.single_worker.isRunning():
            self.single_worker.stop()

    def _on_download_done(self):
        self._set_running(False)
        self.post_progress.setFormat("Complete")
        emit("archiver.download_complete", {"blog": self.blog_input.text().strip()})

    def _on_single_post(self):
        dialog = PostIdDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        post_ids = dialog.get_post_ids()
        if not post_ids:
            return
        blog = self.blog_input.text().strip()
        if not blog:
            QMessageBox.warning(self, "Missing Blog", "Enter a blog name.")
            return
        output = self.output_input.text().strip() or "tumblr_smart"

        # Run single post in a simple thread to avoid blocking UI
        from PySide6.QtCore import QThread, Signal

        class SinglePostThread(QThread):
            log = Signal(str, str)
            done = Signal()

            def run(self):
                service = ArchiverService(blog_name=blog, output_dir=output)
                for pid in post_ids:
                    self.log.emit("INFO", f"Processing post: {pid}")
                    img_dl, vid_dl = service.process_specific_post(pid)
                    self.log.emit("INFO", f"  → {img_dl} images, {vid_dl} videos")
                service.close()
                self.done.emit()

        self.single_worker = SinglePostThread()
        self.single_worker.log.connect(self._append_log)
        self.single_worker.done.connect(lambda: self._set_running(False))
        self._set_running(True)
        self.single_worker.start()

    def _on_status(self):
        output = self.output_input.text().strip() or "tumblr_smart"
        db_path = Path(output) / "downloads.db"
        if not db_path.exists():
            StatusDialog({"error": "No database found. Run a download first."}, self).exec()
            return
        from core.database import Database
        db = Database(db_path)
        status = db.get_status()
        db.close()
        StatusDialog(status, self).exec()

    def _on_rebuild(self):
        reply = QMessageBox.question(self, "Rebuild Database",
                                     "Recreate database from files on disk?\nThis will clear all download history.",
                                     QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply != QMessageBox.Yes:
            return
        blog = self.blog_input.text().strip()
        output = self.output_input.text().strip() or "tumblr_smart"
        self.log_edit.clear()
        self._append_log("INFO", "Rebuilding database...")

        from PySide6.QtCore import QThread, Signal

        class RebuildThread(QThread):
            log = Signal(str, str)
            progress = Signal(int, int)
            done = Signal()

            def run(self):
                service = ArchiverService(blog_name=blog, output_dir=output)
                service.rebuild_database(
                    progress_callback=lambda cur, tot: self.progress.emit(cur, tot),
                )
                service.close()
                self.done.emit()

        self.rebuild_worker = RebuildThread()
        self.rebuild_worker.log.connect(self._append_log)
        self.rebuild_worker.progress.connect(self._update_post_progress)
        self.rebuild_worker.done.connect(lambda: [self._append_log("INFO", "✅ Rebuild complete"), self._set_running(False)])
        self._set_running(True)
        self.rebuild_worker.start()

    # ═══════════════════════════════════════════════════════════════
    # SCHEDULE
    # ═══════════════════════════════════════════════════════════════

    def _on_schedule_toggled(self, checked):
        if checked:
            self._start_schedule()
        else:
            self._stop_schedule()

    def _start_schedule(self):
        self._stop_schedule()
        interval_ms = self.interval_spin.value() * 60 * 1000
        self._schedule_interval = self.interval_spin.value() * 60
        self._schedule_start_time = time.time()
        self.schedule_timer = QTimer(self)
        self.schedule_timer.timeout.connect(self._scheduled_run)
        self.schedule_timer.start(interval_ms)
        self.scheduled = True
        self._countdown_timer = QTimer(self)
        self._countdown_timer.timeout.connect(self._tick_countdown)
        self._countdown_timer.start(1000)
        self.schedule_countdown.setText(f"Next run: {self._schedule_interval // 60:02d}:00")

    def _stop_schedule(self):
        for timer_attr in ('schedule_timer', '_countdown_timer'):
            if hasattr(self, timer_attr) and getattr(self, timer_attr) is not None:
                timer = getattr(self, timer_attr)
                try:
                    timer.stop()
                    timer.deleteLater()
                except Exception:
                    pass
                setattr(self, timer_attr, None)
        self.scheduled = False

    def _scheduled_run(self):
        self._schedule_start_time = time.time()
        self._on_start()

    def _tick_countdown(self):
        elapsed = int(time.time() - self._schedule_start_time)
        remaining = max(0, self._schedule_interval - elapsed)
        mins = remaining // 60
        secs = remaining % 60
        self.schedule_countdown.setText(f"Next run: {mins:02d}:{secs:02d}")