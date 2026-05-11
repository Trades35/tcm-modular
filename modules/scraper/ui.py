"""
Scraper UI — keyword/subreddit input, source toggles, inline log, gallery preview.
"""

import os
import subprocess
import platform
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QCheckBox,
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
    QVBoxLayout,
    QWidget,
)

from core.config import get_config
from .worker import ScraperWorker


class ScraperWidget(QWidget):
    """Scraper tab for pulling images from Reddit and Google Images."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self.worker = None
        self._download_dir = "downloads"
        self._gallery_timer = None
        self._setup_ui()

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

        # Keywords
        kw_group = QGroupBox("Keywords (one per line)")
        kw_layout = QVBoxLayout(kw_group)
        self.keywords_edit = QPlainTextEdit()
        self.keywords_edit.setPlaceholderText("girl\nsunset\naesthetic\n...")
        self.keywords_edit.setMaximumHeight(120)
        kw_layout.addWidget(self.keywords_edit)
        left_layout.addWidget(kw_group)

        # Subreddits
        sub_group = QGroupBox("Subreddits (one per line)")
        sub_layout = QVBoxLayout(sub_group)
        self.subreddits_edit = QPlainTextEdit()
        self.subreddits_edit.setPlaceholderText("pics\nearthporn\n...")
        self.subreddits_edit.setMaximumHeight(120)
        sub_layout.addWidget(self.subreddits_edit)
        left_layout.addWidget(sub_group)

        # Sources
        src_group = QGroupBox("Sources")
        src_layout = QVBoxLayout(src_group)
        self.use_subreddits_cb = QCheckBox("Reddit Subreddits")
        self.use_subreddits_cb.setChecked(True)
        src_layout.addWidget(self.use_subreddits_cb)
        self.use_search_cb = QCheckBox("Reddit Search")
        self.use_search_cb.setChecked(True)
        src_layout.addWidget(self.use_search_cb)
        self.use_google_cb = QCheckBox("Google Images")
        self.use_google_cb.setChecked(True)
        src_layout.addWidget(self.use_google_cb)
        left_layout.addWidget(src_group)

        # Limits
        limit_group = QGroupBox("Limits")
        limit_form = QFormLayout(limit_group)
        self.reddit_limit = QSpinBox()
        self.reddit_limit.setRange(1, 100)
        self.reddit_limit.setValue(25)
        limit_form.addRow("Images per sort:", self.reddit_limit)
        self.google_limit = QSpinBox()
        self.google_limit.setRange(1, 100)
        self.google_limit.setValue(25)
        limit_form.addRow("Google per keyword:", self.google_limit)
        left_layout.addWidget(limit_group)

        # Download path
        path_group = QGroupBox("Save To")
        path_layout = QHBoxLayout(path_group)
        self.path_label = QLabel("downloads")
        self.path_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        path_layout.addWidget(self.path_label, stretch=1)
        browse_btn = QPushButton("...")
        browse_btn.setFixedWidth(40)
        browse_btn.clicked.connect(self._browse_path)
        path_layout.addWidget(browse_btn)
        left_layout.addWidget(path_group)

        # Actions
        actions_group = QGroupBox("Actions")
        actions_layout = QVBoxLayout(actions_group)

        self.start_btn = QPushButton("🔍 Start Scraping")
        self.start_btn.setObjectName("primaryButton")
        self.start_btn.clicked.connect(self._on_start)
        actions_layout.addWidget(self.start_btn)

        self.stop_btn = QPushButton("⏹ Stop")
        self.stop_btn.setObjectName("dangerButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop)
        actions_layout.addWidget(self.stop_btn)

        self.open_downloads_btn = QPushButton("📂 Open Downloads Folder")
        self.open_downloads_btn.clicked.connect(self._open_downloads_folder)
        actions_layout.addWidget(self.open_downloads_btn)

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
        self.log_edit.setStyleSheet(
            "background-color: #11111b; color: #a6adc8; border: 1px solid #45475a; "
            "border-radius: 6px; font-family: 'JetBrains Mono', monospace; font-size: 12px;"
        )
        right.addWidget(self.log_edit, stretch=1)

        layout.addLayout(right, stretch=1)

    # ── Helpers ─────────────────────────────────────────────────

    def _append_log(self, level: str, message: str):
        from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor

        colors = {
            "INFO": QColor("#a6e3a1"),
            "WARNING": QColor("#f9e2af"),
            "ERROR": QColor("#f38ba8"),
            "DEBUG": QColor("#6c7086"),
        }
        color = colors.get(level, QColor("#cdd6f4"))
        fmt = QTextCharFormat()
        fmt.setForeground(color)

        cursor = self.log_edit.textCursor()
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(f"[{level:7s}] {message}\n", fmt)
        self.log_edit.ensureCursorVisible()

    def _get_keywords(self) -> list:
        text = self.keywords_edit.toPlainText().strip()
        return [k.strip() for k in text.split("\n") if k.strip()]

    def _get_subreddits(self) -> list:
        text = self.subreddits_edit.toPlainText().strip()
        return [s.strip() for s in text.split("\n") if s.strip()]

    def _browse_path(self):
        directory = QFileDialog.getExistingDirectory(self, "Select Download Folder", ".")
        if directory:
            self._download_dir = directory
            self.path_label.setText(directory)

    def _open_downloads_folder(self):
        path = self.path_label.text() or "downloads"
        if os.path.exists(path):
            try:
                system = platform.system()
                if system == "Darwin":
                    subprocess.Popen(["open", path])
                elif system == "Windows":
                    os.startfile(path)
                else:
                    subprocess.Popen(["xdg-open", path])
            except Exception:
                pass

    # ── Actions ─────────────────────────────────────────────────

    def _on_start(self):
        keywords = self._get_keywords()
        if not keywords:
            QMessageBox.warning(self, "Missing Keywords", "Enter at least one keyword.")
            return

        subreddits = self._get_subreddits()
        self._download_dir = self.path_label.text() or "downloads"

        self._set_running(True)
        self.log_edit.clear()
        self._append_log("INFO", f"Downloading to: {self._download_dir}")

        self.worker = ScraperWorker(
            download_dir=self._download_dir,
            keywords=keywords,
            subreddits=subreddits,
            images_per_sort=self.reddit_limit.value(),
            google_per_keyword=self.google_limit.value(),
            use_reddit_subreddits=self.use_subreddits_cb.isChecked(),
            use_reddit_search=self.use_search_cb.isChecked(),
            use_google=self.use_google_cb.isChecked(),
        )
        self.worker.log_message.connect(self._append_log)
        self.worker.scrape_complete.connect(self._on_done)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_stop(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()

    def _on_done(self, total: int):
        self._set_running(False)
        self._append_log("INFO", f"✅ Scraping complete! {total} new image(s) downloaded.")
        QMessageBox.information(self, "Done", f"Scraping complete!\n\n{total} new image(s) saved to:\n{self._download_dir}")

    def _on_error(self, message: str):
        self._set_running(False)
        self._append_log("ERROR", message)
        QMessageBox.critical(self, "Error", message)

    def _set_running(self, running: bool):
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)

    def showEvent(self, event):
        super().showEvent(event)
        # Refresh anything needed when tab becomes visible