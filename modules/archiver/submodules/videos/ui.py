"""
Videos sub-module UI — media browser with thumbnail list,
database-driven metadata panel, and quick actions.
"""

import os
import subprocess
from pathlib import Path

from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import QPixmap, QAction, QCursor, QIcon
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


THUMB_SIZE = 64


class VideosWidget(QWidget):
    """Videos tab with thumbnail list and database-backed details panel."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._videos_dir = None
        self._archiver = None
        self._db = None
        self._files = []
        self._current_file = None
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # ── Controls bar ────────────────────────────────────────
        controls = QHBoxLayout()
        self.dir_label = QLabel("No profile selected")
        self.dir_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        controls.addWidget(self.dir_label)
        controls.addStretch()
        self.count_label = QLabel("")
        self.count_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        controls.addWidget(self.count_label)
        refresh_btn = QPushButton("🔄 Refresh")
        refresh_btn.clicked.connect(self.refresh)
        controls.addWidget(refresh_btn)
        layout.addLayout(controls)

        # ── Splitter: list | details ────────────────────────────
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: file list
        self.file_list = QListWidget()
        self.file_list.setIconSize(QSize(THUMB_SIZE, THUMB_SIZE))
        self.file_list.setStyleSheet("QListWidget { background-color: #1e1e2e; border: none; }")
        self.file_list.setMinimumWidth(200)
        self.file_list.currentItemChanged.connect(self._on_file_selected)
        self.file_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.file_list.customContextMenuRequested.connect(self._on_context_menu)
        splitter.addWidget(self.file_list)

        # Right: details
        right_panel = QVBoxLayout()
        right_panel.setSpacing(8)

        self.preview_label = QLabel("Select a video")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumHeight(200)
        self.preview_label.setStyleSheet(
            "background-color: #11111b; border-radius: 6px; color: #6c7086; font-size: 14px;"
        )
        right_panel.addWidget(self.preview_label)

        # Quick actions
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

        # Info
        self.info_edit = QTextEdit()
        self.info_edit.setReadOnly(True)
        self.info_edit.setMaximumHeight(200)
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

    # ═══════════════════════════════════════════════════════════════
    # PUBLIC
    # ═══════════════════════════════════════════════════════════════

    def set_archiver(self, archiver):
        self._archiver = archiver

    def on_profile_changed(self, name: str):
        if self._archiver:
            output_dir = self._archiver.get_output_dir()
            if output_dir:
                self._videos_dir = Path(output_dir) / "videos"
                self._db = Path(output_dir) / "downloads.db"
                self.dir_label.setText(str(self._videos_dir))
                self.refresh()

    def refresh(self):
        self.file_list.clear()
        self.preview_label.setText("Select a video")
        self.info_edit.clear()
        self._files = []
        self._current_file = None
        self._set_buttons_enabled(False)

        if not self._videos_dir or not self._videos_dir.exists():
            self.dir_label.setText("No videos directory found")
            self.count_label.setText("")
            return

        video_files = sorted(
            [f for f in self._videos_dir.iterdir()
             if f.is_file() and f.suffix.lower() in (".mp4", ".webm", ".mov")],
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )

        self._files = video_files
        self.count_label.setText(f"{len(video_files)} videos")

        if not video_files:
            return

        for fp in video_files[:500]:
            item = QListWidgetItem(os.path.basename(fp.stem))
            item.setData(Qt.ItemDataRole.UserRole, str(fp))
            item.setIcon(QIcon.fromTheme("video-x-generic"))
            self.file_list.addItem(item)

    def _on_file_selected(self, current, previous):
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
        lines = self._build_info_lines(filepath, post_id)
        self.info_edit.setText("\n".join(lines))

    def _build_info_lines(self, filepath: str, post_id: str) -> list:
        lines = []
        file_size = os.path.getsize(filepath)
        size_str = (
            f"{file_size / 1024:.1f} KB"
            if file_size < 1024 * 1024
            else f"{file_size / 1024 / 1024:.1f} MB"
        )

        lines.append(f"🎬 Post ID: {post_id}")
        lines.append(f"📁 File: {os.path.basename(filepath)}")
        lines.append(f"💾 Size: {size_str}")

        if self._db and self._db.exists():
            import sqlite3
            try:
                conn = sqlite3.connect(str(self._db))
                conn.row_factory = sqlite3.Row
                c = conn.cursor()

                c.execute(
                    "SELECT downloaded_at, video_url FROM downloaded_videos "
                    "WHERE filename = ? AND success = 1",
                    (os.path.basename(filepath),),
                )
                row = c.fetchone()
                if row:
                    lines.append(f"📥 Downloaded: {row['downloaded_at']}")

                c.execute(
                    "SELECT title, caption, tags, post_url FROM post_text "
                    "WHERE post_id = ?",
                    (post_id,),
                )
                text_row = c.fetchone()
                if text_row:
                    lines.append(f"🔗 URL: {text_row['post_url']}")
                    if text_row["tags"]:
                        lines.append(f"🏷 Tags: {text_row['tags']}")
                    lines.append("")
                    lines.append("📝 Content:")
                    if text_row["title"]:
                        lines.append(f"   Title: {text_row['title']}")
                    if text_row["caption"]:
                        caption_clean = text_row["caption"][:400]
                        lines.append(f"   {caption_clean}")

                conn.close()
            except Exception:
                pass

        text_dir = Path(filepath).parent.parent / "text"
        text_file = text_dir / f"{post_id}.txt"
        if text_file.exists():
            try:
                with open(text_file, "r", encoding="utf-8") as f:
                    text_content = f.read()
                for line in text_content.split("\n"):
                    if line.startswith("URL:") and "🔗" not in "\n".join(lines):
                        lines.insert(3, f"🔗 {line.strip()}")
                    if line.startswith("Type:"):
                        lines.insert(3, f"📋 {line.strip()}")
            except Exception:
                pass

        return lines

    # ═══════════════════════════════════════════════════════════════
    # BUTTON ACTIONS
    # ═══════════════════════════════════════════════════════════════

    def _play_current(self):
        if self._current_file:
            self._open_system(self._current_file)

    def _open_current_folder(self):
        if self._current_file:
            self._open_system(str(Path(self._current_file).parent))

    def _open_current_text(self):
        if self._current_file:
            post_id = os.path.basename(self._current_file).split("_")[0]
            text_file = Path(self._current_file).parent.parent / "text" / f"{post_id}.txt"
            if text_file.exists():
                self._open_system(str(text_file))

    def _copy_current_path(self):
        if self._current_file:
            QApplication.clipboard().setText(self._current_file)

    def _open_system(self, path: str):
        try:
            system = __import__("platform").system()
            if system == "Darwin":
                subprocess.Popen(["open", path])
            elif system == "Windows":
                os.startfile(path)
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception:
            pass

    def _set_buttons_enabled(self, enabled: bool):
        self.play_btn.setEnabled(enabled)
        self.folder_btn.setEnabled(enabled)
        self.text_btn.setEnabled(enabled)
        self.copy_btn.setEnabled(enabled)

    # ═══════════════════════════════════════════════════════════════
    # CONTEXT MENU
    # ═══════════════════════════════════════════════════════════════

    def _on_context_menu(self, pos):
        item = self.file_list.itemAt(pos)
        if not item:
            return
        filepath = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        menu.addAction("🎬 Play Video", lambda: (
            setattr(self, '_current_file', filepath), self._play_current()
        ))
        menu.addAction("📁 Open Containing Folder", lambda: self._open_system(str(Path(filepath).parent)))
        post_id = os.path.basename(filepath).split("_")[0]
        text_file = Path(filepath).parent.parent / "text" / f"{post_id}.txt"
        if text_file.exists():
            menu.addAction("📝 View Linked Text", lambda: self._open_system(str(text_file)))
        menu.addSeparator()
        menu.addAction("📋 Copy File Path", lambda: QApplication.clipboard().setText(filepath))
        menu.addAction("💾 Save As...", lambda: self._save_as(filepath))
        menu.exec(QCursor.pos())

    def _save_as(self, source: str):
        dest, _ = QFileDialog.getSaveFileName(
            self, "Save Video As", os.path.basename(source),
            "Videos (*.mp4 *.webm *.mov)"
        )
        if dest:
            import shutil
            shutil.copy2(source, dest)