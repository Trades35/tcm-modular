"""
Videos sub-module UI — thumbnail list with metadata panel and actions.
Metadata rendering delegates to build_info_lines() in metadata.py.
"""

import os
import platform
import shutil
import subprocess
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QCursor, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from modules.archiver.metadata import build_info_lines

THUMB_SIZE = 64


class VideosWidget(QWidget):
    """Videos tab with thumbnail list and database-backed details panel."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._videos_dir: Path | None = None
        self._db_path: Path | None = None
        self._text_dir: Path | None = None
        self._archiver = None
        self._current_file: str | None = None
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        controls = QHBoxLayout()
        self.dir_label = QLabel("No profile selected")
        self.dir_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        controls.addWidget(self.dir_label)
        controls.addStretch()

        self.status_label = QLabel("Ready")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        controls.addWidget(self.status_label)

        self.count_label = QLabel("")
        self.count_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        controls.addWidget(self.count_label)

        refresh_btn = QPushButton("🔄 Refresh")
        refresh_btn.clicked.connect(self.refresh)
        controls.addWidget(refresh_btn)
        layout.addLayout(controls)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.file_list = QListWidget()
        self.file_list.setIconSize(QSize(THUMB_SIZE, THUMB_SIZE))
        self.file_list.setStyleSheet("QListWidget { background-color: #1e1e2e; border: none; }")
        self.file_list.setMinimumWidth(200)
        self.file_list.currentItemChanged.connect(self._on_file_selected)
        self.file_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.file_list.customContextMenuRequested.connect(self._on_context_menu)
        splitter.addWidget(self.file_list)

        right_panel = QVBoxLayout()
        right_panel.setSpacing(8)

        self.preview_label = QLabel("Select a video")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumHeight(200)
        self.preview_label.setStyleSheet(
            "background-color: #11111b; border-radius: 6px; color: #6c7086; font-size: 14px;"
        )
        right_panel.addWidget(self.preview_label)

        actions_row = QHBoxLayout()
        actions_row.setSpacing(8)
        self.play_btn = QPushButton("🎬 Play")
        self.play_btn.setObjectName("primaryButton")
        self.play_btn.clicked.connect(self._play_current)
        actions_row.addWidget(self.play_btn)
        self.folder_btn = QPushButton("📁 Folder")
        self.folder_btn.clicked.connect(self._open_current_folder)
        actions_row.addWidget(self.folder_btn)
        self.text_btn = QPushButton("📝 Text")
        self.text_btn.clicked.connect(self._open_current_text)
        actions_row.addWidget(self.text_btn)
        self.copy_btn = QPushButton("📋 Copy Path")
        self.copy_btn.clicked.connect(self._copy_current_path)
        actions_row.addWidget(self.copy_btn)
        right_panel.addLayout(actions_row)

        self.info_edit = QTextEdit()
        self.info_edit.setReadOnly(True)
        self.info_edit.setMaximumHeight(280)
        self.info_edit.setStyleSheet("""
            QTextEdit {
                background-color: #181825;
                border-radius: 6px;
                border: 1px solid #313244;
                color: #cdd6f4;
                font-size: 12px;
            }
        """)
        right_panel.addWidget(self.info_edit)

        right_widget = QWidget()
        right_widget.setLayout(right_panel)
        splitter.addWidget(right_widget)
        splitter.setSizes([250, 550])
        layout.addWidget(splitter, stretch=1)
        self._set_buttons_enabled(False)

    def set_archiver(self, archiver):
        self._archiver = archiver

    def on_profile_changed(self, name: str):
        if not self._archiver:
            return
        output_dir = self._archiver.get_output_dir()
        if not output_dir:
            return
        base = Path(output_dir)
        self._videos_dir = base / "videos"
        self._db_path = base / "downloads.db"
        self._text_dir = base / "text"
        self.dir_label.setText(str(self._videos_dir))
        self.refresh()

    def refresh(self):
        self.file_list.clear()
        self.preview_label.setText("Select a video")
        self.info_edit.clear()
        self._current_file = None
        self._set_buttons_enabled(False)

        self.status_label.setText("⏳ Loading videos...")
        self.status_label.setStyleSheet("color: #f9e2af; font-size: 12px;")

        if not self._videos_dir or not self._videos_dir.exists():
            self.dir_label.setText("No videos directory found")
            self.count_label.setText("")
            self.status_label.setText("📭 No videos directory found")
            self.status_label.setStyleSheet("color: #6c7086; font-size: 12px;")
            return

        files = sorted(
            [
                f for f in self._videos_dir.iterdir()
                if f.is_file() and f.suffix.lower() in (".mp4", ".webm", ".mov")
            ],
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )

        self.count_label.setText(f"{len(files)} videos")

        if not files:
            self.status_label.setText("📭 No videos found")
            self.status_label.setStyleSheet("color: #6c7086; font-size: 12px;")
            return

        self.status_label.setText(f"✅ Displaying {len(files)} videos")
        self.status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")

        for fp in files[:500]:
            item = QListWidgetItem(fp.stem)
            item.setData(Qt.ItemDataRole.UserRole, str(fp))
            item.setIcon(QIcon.fromTheme("video-x-generic"))
            self.file_list.addItem(item)

    def _on_file_selected(self, current: QListWidgetItem | None, _previous):
        if not current:
            self._set_buttons_enabled(False)
            return
        filepath = current.data(Qt.ItemDataRole.UserRole)
        if not filepath or not os.path.exists(filepath):
            self._set_buttons_enabled(False)
            return
        self._current_file = filepath
        self._set_buttons_enabled(True)
        self.preview_label.setText("🎬 Video Selected")
        self.preview_label.setStyleSheet(
            "background-color: #11111b; border-radius: 6px; color: #cdd6f4; font-size: 24px;"
        )
        post_id = os.path.basename(filepath).split("_")[0]
        lines = build_info_lines(
            filepath, post_id,
            db_path=self._db_path,
            text_dir=self._text_dir,
            media_type="video",
        )
        self.info_edit.setText("\n".join(lines))

    def _play_current(self):
        if self._current_file:
            self._open_system(self._current_file)

    def _open_current_folder(self):
        if self._current_file:
            self._open_system(str(Path(self._current_file).parent))

    def _open_current_text(self):
        if not self._current_file or not self._text_dir:
            return
        post_id = os.path.basename(self._current_file).split("_")[0]
        text_file = self._text_dir / f"{post_id}.txt"
        if text_file.exists():
            self._open_system(str(text_file))

    def _copy_current_path(self):
        if self._current_file:
            QApplication.clipboard().setText(self._current_file)

    def _open_system(self, path: str):
        try:
            system = platform.system()
            if system == "Darwin":
                subprocess.Popen(["open", path])
            elif system == "Windows":
                os.startfile(path)  # noqa: S606
            else:
                subprocess.Popen(["xdg-open", path])
        except OSError:
            pass

    def _set_buttons_enabled(self, enabled: bool):
        for btn in (self.play_btn, self.folder_btn, self.text_btn, self.copy_btn):
            btn.setEnabled(enabled)

    def _on_context_menu(self, pos):
        item = self.file_list.itemAt(pos)
        if not item:
            return
        filepath = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        menu.addAction(
            "🎬 Play Video",
            lambda: (setattr(self, "_current_file", filepath), self._play_current()),
        )
        menu.addAction(
            "📁 Open Containing Folder",
            lambda: self._open_system(str(Path(filepath).parent)),
        )
        post_id = os.path.basename(filepath).split("_")[0]
        text_file = self._text_dir / f"{post_id}.txt" if self._text_dir else None
        if text_file and text_file.exists():
            menu.addAction("📝 View Linked Text", lambda: self._open_system(str(text_file)))
        menu.addSeparator()
        menu.addAction(
            "📋 Copy File Path",
            lambda: QApplication.clipboard().setText(filepath),
        )
        menu.addAction("💾 Save As...", lambda: self._save_as(filepath))
        menu.exec(QCursor.pos())

    def _save_as(self, source: str):
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Save Video As",
            os.path.basename(source),
            "Videos (*.mp4 *.webm *.mov)",
        )
        if dest:
            shutil.copy2(source, dest)