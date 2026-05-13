"""
Log sub-module UI — color-coded log panel with stats and progress.
"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class LogWidget(QWidget):
    """Log tab with stats, progress bars, and color-coded log output."""

    COLORS = {
        "INFO": QColor("#a6e3a1"),
        "WARNING": QColor("#f9e2af"),
        "ERROR": QColor("#f38ba8"),
        "DEBUG": QColor("#6c7086"),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._show_debug = False
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # ── Progress Bars ───────────────────────────────────────
        progress_group = QGroupBox("Progress")
        progress_layout = QVBoxLayout(progress_group)

        self.post_progress_bar = QProgressBar()
        self.post_progress_bar.setFormat("Ready")
        progress_layout.addWidget(self.post_progress_bar)

        self.fetch_progress_bar = QProgressBar()
        self.fetch_progress_bar.setFormat("Fetch")
        self.fetch_progress_bar.setVisible(False)
        progress_layout.addWidget(self.fetch_progress_bar)

        layout.addWidget(progress_group)

        # ── Stats ───────────────────────────────────────────────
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
            label.setStyleSheet("font-weight: bold;")
            stats_layout.addRow(QLabel(display), label)
            self.stat_labels[key] = label

        layout.addWidget(stats_group)

        # ── Log Output ──────────────────────────────────────────
        log_group = QGroupBox("Log")
        log_layout = QVBoxLayout(log_group)

        # Controls
        controls = QHBoxLayout()
        self.auto_scroll_cb = QCheckBox("Auto-scroll")
        self.auto_scroll_cb.setChecked(True)
        controls.addWidget(self.auto_scroll_cb)
        self.show_debug_cb = QCheckBox("Show DEBUG")
        self.show_debug_cb.toggled.connect(self._on_debug_toggled)
        controls.addWidget(self.show_debug_cb)
        controls.addStretch()
        clear_btn = QPushButton("Clear")
        clear_btn.clicked.connect(self.clear_log)
        controls.addWidget(clear_btn)
        log_layout.addLayout(controls)

        self.log_edit = QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        self.log_edit.setMaximumBlockCount(10000)
        log_layout.addWidget(self.log_edit)

        layout.addWidget(log_group, stretch=1)

    # ═══════════════════════════════════════════════════════════════
    # PUBLIC INTERFACE (called by Archiver container)
    # ═══════════════════════════════════════════════════════════════

    def append_log(self, level: str, message: str):
        """Add a log message. Called by ArchiverWidget.log_to_all()."""
        if level == "DEBUG" and not self._show_debug:
            return
        color = self.COLORS.get(level.upper(), QColor("#cdd6f4"))
        fmt = QTextCharFormat()
        fmt.setForeground(color)
        cursor = self.log_edit.textCursor()
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(f"[{level.upper():7s}] {message}\n", fmt)
        if self.auto_scroll_cb.isChecked():
            self.log_edit.ensureCursorVisible()

    def update_stats(self, stats: dict):
        """Update statistics display."""
        for key, label in self.stat_labels.items():
            label.setText(str(stats.get(key, 0)))

    def set_fetch_progress(self, current: int, total: int):
        """Update fetch progress bar."""
        self.fetch_progress_bar.setVisible(True)
        self.fetch_progress_bar.setMaximum(max(total, 1))
        self.fetch_progress_bar.setValue(current)
        self.fetch_progress_bar.setFormat(f"Fetching: {current}/{total} posts (%p%)")

    def set_post_progress(self, current: int, total: int):
        """Update post progress bar."""
        self.post_progress_bar.setMaximum(max(total, 1))
        self.post_progress_bar.setValue(current)
        self.post_progress_bar.setFormat(f"Post {current}/{total} (%p%)")

    def on_profile_changed(self, name: str):
        """Called when blog profile changes."""
        self.clear_log()

    # ═══════════════════════════════════════════════════════════════
    # INTERNAL
    # ═══════════════════════════════════════════════════════════════

    def _on_debug_toggled(self, checked: bool):
        self._show_debug = checked

    def clear_log(self):
        self.log_edit.clear()
        self.post_progress_bar.setFormat("Ready")
        self.post_progress_bar.setMaximum(1)
        self.post_progress_bar.setValue(0)
        self.fetch_progress_bar.setVisible(False)
        for label in self.stat_labels.values():
            label.setText("0")