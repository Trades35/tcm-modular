"""
Gallery sub-module UI — media browser with thumbnail list,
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

from PIL import Image
from PIL.ImageQt import ImageQt


THUMB_SIZE = 64
PREVIEW_SIZE = (500, 400)


class GalleryWidget(QWidget):
    """Gallery tab with thumbnail list and database-backed details panel."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._images_dir = None
        self._archiver = None
        self._db_path = None
        self._text_dir = None
        self._files = []
        self._current_file = None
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

        # ── Status label ──────────────────────────────────────────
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

        self.preview_label = QLabel("Select an image")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumHeight(300)
        self.preview_label.setStyleSheet(
            "background-color: #11111b; border-radius: 6px; color: #6c7086; font-size: 14px;"
        )
        right_panel.addWidget(self.preview_label, stretch=1)

        actions_row = QHBoxLayout()
        actions_row.setSpacing(8)
        self.view_btn = QPushButton("🖼️ View")
        self.view_btn.clicked.connect(self._view_current)
        actions_row.addWidget(self.view_btn)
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

    # ═══════════════════════════════════════════════════════════════
    # PUBLIC
    # ═══════════════════════════════════════════════════════════════

    def set_archiver(self, archiver):
        self._archiver = archiver

    def on_profile_changed(self, name: str):
        if self._archiver:
            output_dir = self._archiver.get_output_dir()
            if output_dir:
                self._images_dir = Path(output_dir) / "images"
                self._db_path = Path(output_dir) / "downloads.db"
                self._text_dir = Path(output_dir) / "text"
                self.dir_label.setText(str(self._images_dir))
                self.refresh()

    def refresh(self):
        self.file_list.clear()
        self.preview_label.setText("Select an image")
        self.info_edit.clear()
        self._files = []
        self._current_file = None
        self._set_buttons_enabled(False)

        # ── Update status ──────────────────────────────────────────
        self.status_label.setText("⏳ Loading gallery...")
        self.status_label.setStyleSheet("color: #f9e2af; font-size: 12px;")

        if not self._images_dir or not self._images_dir.exists():
            self.dir_label.setText("No images directory found")
            self.count_label.setText("")
            self.status_label.setText("📭 No images directory found")
            self.status_label.setStyleSheet("color: #6c7086; font-size: 12px;")
            return

        image_files = sorted(
            [f for f in self._images_dir.iterdir()
             if f.is_file() and f.suffix.lower() in (".jpg", ".jpeg", ".png", ".gif", ".webp")],
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )

        self._files = image_files
        self.count_label.setText(f"{len(image_files)} images")

        if not image_files:
            self.status_label.setText("📭 No images found")
            self.status_label.setStyleSheet("color: #6c7086; font-size: 12px;")
            return

        self.status_label.setText(f"✅ Displaying {len(image_files)} images")
        self.status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")

        for fp in image_files[:500]:
            item = QListWidgetItem(os.path.basename(fp.stem))
            item.setData(Qt.ItemDataRole.UserRole, str(fp))
            try:
                img = Image.open(fp)
                img.thumbnail((THUMB_SIZE, THUMB_SIZE), Image.Resampling.LANCZOS)
                qimg = ImageQt(img.convert("RGBA"))
                item.setIcon(QIcon(QPixmap.fromImage(qimg)))
            except Exception:
                pass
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

        try:
            img = Image.open(filepath)
            img.thumbnail(PREVIEW_SIZE, Image.Resampling.LANCZOS)
            qimg = ImageQt(img.convert("RGBA"))
            self.preview_label.setPixmap(QPixmap.fromImage(qimg))
            self.preview_label.setStyleSheet("background-color: #11111b; border-radius: 6px;")
        except Exception:
            self.preview_label.setText("⚠️ Failed to load")
            self.preview_label.setStyleSheet(
                "background-color: #11111b; border-radius: 6px; color: #f38ba8; font-size: 14px;"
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

        try:
            with Image.open(filepath) as img:
                dims = f"{img.size[0]}x{img.size[1]}"
        except Exception:
            dims = "unknown"

        lines.append(f"📄 Post ID: {post_id}")
        lines.append(f"📁 Our file: {os.path.basename(filepath)}")
        lines.append(f"📐 Dimensions: {dims}")
        lines.append(f"💾 Size: {size_str}")

        # ── Database ────────────────────────────────────────────
        db_url = ""
        db_tags = ""
        db_title = ""
        db_caption = ""
        db_downloaded = ""
        db_posted = ""
        original_name = ""

        if self._db_path and self._db_path.exists():
            import sqlite3
            try:
                conn = sqlite3.connect(str(self._db_path))
                conn.row_factory = sqlite3.Row
                c = conn.cursor()

                c.execute(
                    "SELECT downloaded_at, original_filename FROM downloaded_images "
                    "WHERE filename = ? AND success = 1",
                    (os.path.basename(filepath),),
                )
                row = c.fetchone()
                if row:
                    db_downloaded = row["downloaded_at"]
                    original_name = row["original_filename"] or ""

                c.execute(
                    "SELECT title, caption, tags, post_url FROM post_text "
                    "WHERE post_id = ?",
                    (post_id,),
                )
                text_row = c.fetchone()
                if text_row:
                    db_url = text_row["post_url"] or ""
                    db_tags = text_row["tags"] or ""
                    db_title = text_row["title"] or ""
                    db_caption = text_row["caption"] or ""

                c.execute(
                    "SELECT post_date FROM processed_posts WHERE post_id = ?",
                    (post_id,),
                )
                proc_row = c.fetchone()
                if proc_row and proc_row["post_date"]:
                    db_posted = proc_row["post_date"]

                # Check for reposts
                c.execute(
                    "SELECT content_hash FROM downloaded_images WHERE filename = ?",
                    (os.path.basename(filepath),),
                )
                hash_row = c.fetchone()
                if hash_row and hash_row["content_hash"]:
                    c.execute(
                        "SELECT post_id, filename FROM downloaded_images "
                        "WHERE content_hash = ? AND filename != ?",
                        (hash_row["content_hash"], os.path.basename(filepath)),
                    )
                    dupes = c.fetchall()
                    if dupes:
                        lines.append("")
                        lines.append("🔄 Same image also posted as:")
                        for d in dupes[:10]:
                            lines.append(f"   Post {d['post_id']} → {d['filename']}")
                        if len(dupes) > 10:
                            lines.append(f"   ... and {len(dupes) - 10} more")

                conn.close()
            except Exception:
                pass

        # ── Original filename ───────────────────────────────────
        if original_name:
            lines.insert(2, f"📁 Original: {original_name}")

        # ── Text file fallback ──────────────────────────────────
        txt_url = ""
        txt_type = ""
        txt_tags = ""
        txt_title = ""
        txt_body = ""
        txt_posted = ""

        text_file = self._text_dir / f"{post_id}.txt" if self._text_dir else None
        if text_file and text_file.exists():
            try:
                with open(text_file, "r", encoding="utf-8") as f:
                    content = f.read()

                for line in content.split("\n"):
                    line = line.strip()
                    if line.startswith("URL:") and not txt_url:
                        txt_url = line[4:].strip()
                    elif line.startswith("Type:") and not txt_type:
                        txt_type = line[5:].strip()
                    elif line.startswith("TAGS:") and not txt_tags:
                        txt_tags = line[6:].strip()
                    elif line.startswith("Posted:") and not txt_posted:
                        txt_posted = line[7:].strip()

                title_match = content.split("TITLE:\n")
                if len(title_match) > 1:
                    txt_title = title_match[1].split("\n\n")[0].strip()

                caption_match = content.split("CAPTION:\n")
                if len(caption_match) > 1:
                    caption_end = caption_match[1].split("\n\n")[0]
                    if caption_end.strip():
                        db_caption = caption_end.strip()

                body_match = content.split("BODY:\n")
                if len(body_match) > 1:
                    body_end = body_match[1].split("\n\n")[0]
                    txt_body = body_end.strip()

            except Exception:
                pass

        # ── Assemble ────────────────────────────────────────────
        posted = db_posted or txt_posted
        if posted:
            lines.append(f"📅 Posted: {posted}")
        if db_downloaded:
            lines.append(f"📥 Downloaded: {db_downloaded}")

        url = db_url or txt_url
        if url:
            lines.append(f"🔗 URL: {url}")
        if txt_type:
            lines.append(f"📋 Type: {txt_type}")

        tags = db_tags or txt_tags
        if tags:
            lines.append(f"🏷 Tags: {tags}")

        title = db_title or txt_title
        if title:
            lines.append(f"📌 Title: {title}")

        if db_caption:
            clean = db_caption[:600]
            if len(db_caption) > 600:
                clean += "..."
            lines.append("")
            lines.append("📝 Caption:")
            lines.append(f"   {clean}")
        elif txt_body:
            clean = txt_body[:600]
            if len(txt_body) > 600:
                clean += "..."
            lines.append("")
            lines.append("📝 Body:")
            lines.append(f"   {clean}")

        return lines

    # ═══════════════════════════════════════════════════════════════
    # BUTTONS
    # ═══════════════════════════════════════════════════════════════

    def _view_current(self):
        if self._current_file:
            self._open_system(self._current_file)

    def _open_current_folder(self):
        if self._current_file:
            self._open_system(str(Path(self._current_file).parent))

    def _open_current_text(self):
        if self._current_file:
            post_id = os.path.basename(self._current_file).split("_")[0]
            text_file = self._text_dir / f"{post_id}.txt" if self._text_dir else None
            if text_file and text_file.exists():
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
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception:
            pass

    def _set_buttons_enabled(self, enabled: bool):
        self.view_btn.setEnabled(enabled)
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
        menu.addAction("🖼️ View Full Size", lambda: self._open_system(filepath))
        menu.addAction("📁 Open Containing Folder", lambda: self._open_system(str(Path(filepath).parent)))
        post_id = os.path.basename(filepath).split("_")[0]
        text_file = self._text_dir / f"{post_id}.txt" if self._text_dir else None
        if text_file and text_file.exists():
            menu.addAction("📝 View Linked Text", lambda: self._open_system(str(text_file)))
        menu.addSeparator()
        menu.addAction("📋 Copy File Path", lambda: QApplication.clipboard().setText(filepath))
        menu.addAction("💾 Save As...", lambda: self._save_as(filepath))
        menu.exec(QCursor.pos())

    def _save_as(self, source: str):
        dest, _ = QFileDialog.getSaveFileName(
            self, "Save Image As", os.path.basename(source),
            "Images (*.jpg *.jpeg *.png *.gif *.webp)"
        )
        if dest:
            import shutil
            shutil.copy2(source, dest)