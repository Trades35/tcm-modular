"""
Gallery sub-module UI — image thumbnail list with preview,
metadata panel, and quick actions.

All metadata rendering is delegated to build_info_lines() in
modules/archiver/metadata.py — no more duplicated 120-line method
across gallery / videos / text.
"""

import os
import shutil
import subprocess
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QCursor, QIcon, QPainter, QPen, QPixmap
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

from modules.archiver.metadata import build_info_lines

THUMB_SIZE = 64
PREVIEW_SIZE = (500, 400)


class GalleryWidget(QWidget):
    """Gallery tab with thumbnail list and database-backed details panel."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._images_dir: Path | None = None
        self._db_path: Path | None = None
        self._text_dir: Path | None = None
        self._archiver = None
        self._files: list[Path] = []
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
        if not self._archiver:
            return
        output_dir = self._archiver.get_output_dir()
        if not output_dir:
            return
        base = Path(output_dir)
        self._images_dir = base / "images"
        self._db_path = base / "downloads.db"
        self._text_dir = base / "text"
        self.dir_label.setText(str(self._images_dir))
        self.refresh()

    def get_selected_post_id(self) -> str | None:
        if not self._current_file:
            return None
        return self._post_id_from_path(self._current_file)

    @staticmethod
    def _post_id_from_path(filepath: str | Path) -> str:
        return Path(filepath).name.split("_")[0]

    def _text_file_for_image(self, filepath: str | Path) -> Path | None:
        if not self._text_dir:
            return None
        text_file = self._text_dir / f"{self._post_id_from_path(filepath)}.txt"
        return text_file if text_file.is_file() else None

    def refresh(self):
        self.file_list.clear()
        self.preview_label.setText("Select an image")
        self.info_edit.clear()
        self._files = []
        self._current_file = None
        self._set_buttons_enabled(False)

        self.status_label.setText("⏳ Loading gallery...")
        self.status_label.setStyleSheet("color: #f9e2af; font-size: 12px;")

        if not self._images_dir or not self._images_dir.exists():
            self.dir_label.setText("No images directory found")
            self.count_label.setText("")
            self.status_label.setText("📭 No images directory found")
            self.status_label.setStyleSheet("color: #6c7086; font-size: 12px;")
            return

        files = sorted(
            [
                f for f in self._images_dir.iterdir()
                if f.is_file() and f.suffix.lower() in (".jpg", ".jpeg", ".png", ".gif", ".webp")
            ],
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )

        self._files = files
        text_post_ids = {
            text_file.stem for text_file in self._text_dir.glob("*.txt")
        } if self._text_dir and self._text_dir.is_dir() else set()
        text_count = sum(self._post_id_from_path(fp) in text_post_ids for fp in files)
        self.count_label.setText(f"{len(files)} images · {text_count} with text")

        if not files:
            self.status_label.setText("📭 No images found")
            self.status_label.setStyleSheet("color: #6c7086; font-size: 12px;")
            return

        self.status_label.setText(f"✅ Displaying {len(files)} images")
        self.status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")

        for fp in files[:500]:
            item = QListWidgetItem(fp.stem)
            item.setData(Qt.ItemDataRole.UserRole, str(fp))
            has_text = self._post_id_from_path(fp) in text_post_ids
            if has_text:
                item.setToolTip("A linked text file is available. Select this image and click Text to open it.")
            try:
                img = Image.open(fp)
                img.thumbnail((THUMB_SIZE, THUMB_SIZE), Image.Resampling.LANCZOS)
                qimg = ImageQt(img.convert("RGBA"))
                source = QPixmap.fromImage(qimg).scaled(
                    THUMB_SIZE,
                    THUMB_SIZE,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                thumbnail = QPixmap(THUMB_SIZE, THUMB_SIZE)
                thumbnail.fill(QColor("#11111b"))
                image_painter = QPainter(thumbnail)
                image_painter.drawPixmap(
                    (THUMB_SIZE - source.width()) // 2,
                    (THUMB_SIZE - source.height()) // 2,
                    source,
                )
                image_painter.end()
                if has_text:
                    self._paint_text_badge(thumbnail)
                item.setIcon(QIcon(thumbnail))
            except Exception:
                pass
            self.file_list.addItem(item)

    @staticmethod
    def _paint_text_badge(thumbnail: QPixmap) -> None:
        """Overlay a small document badge on thumbnails with linked text."""
        painter = QPainter(thumbnail)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        x = thumbnail.width() - 23
        y = thumbnail.height() - 23
        painter.setPen(QPen(QColor("#cba6f7"), 1.5))
        painter.setBrush(QColor("#181825"))
        painter.drawRoundedRect(x, y, 21, 21, 5, 5)
        painter.setBrush(QColor("#cba6f7"))
        painter.drawRoundedRect(x + 6, y + 4, 9, 13, 1, 1)
        painter.setPen(QPen(QColor("#181825"), 1))
        painter.drawLine(x + 8, y + 8, x + 13, y + 8)
        painter.drawLine(x + 8, y + 11, x + 13, y + 11)
        painter.drawLine(x + 8, y + 14, x + 12, y + 14)
        painter.end()

    # ═══════════════════════════════════════════════════════════════
    # INTERNAL
    # ═══════════════════════════════════════════════════════════════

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

        post_id = self._post_id_from_path(filepath)
        lines = build_info_lines(
            filepath,
            post_id,
            db_path=self._db_path,
            text_dir=self._text_dir,
            media_type="image",
        )
        self.info_edit.setText("\n".join(lines))

    def _view_current(self):
        if self._current_file:
            self._open_system(self._current_file)

    def _open_current_folder(self):
        if self._current_file:
            self._open_system(str(Path(self._current_file).parent))

    def _open_current_text(self):
        if not self._current_file or not self._text_dir:
            return
        text_file = self._text_file_for_image(self._current_file)
        if text_file:
            self._open_system(str(text_file))

    def _copy_current_path(self):
        if self._current_file:
            QApplication.clipboard().setText(self._current_file)

    def _open_system(self, path: str):
        import platform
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
        for btn in (self.view_btn, self.folder_btn, self.copy_btn):
            btn.setEnabled(enabled)
        self.text_btn.setEnabled(
            enabled and bool(self._current_file and self._text_file_for_image(self._current_file))
        )

    def _on_context_menu(self, pos):
        item = self.file_list.itemAt(pos)
        if not item:
            return
        filepath = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        menu.addAction("🖼️ View Full Size", lambda: self._open_system(filepath))
        menu.addAction(
            "📁 Open Containing Folder",
            lambda: self._open_system(str(Path(filepath).parent)),
        )
        text_file = self._text_file_for_image(filepath)
        if text_file:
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
            "Save Image As",
            os.path.basename(source),
            "Images (*.jpg *.jpeg *.png *.gif *.webp)",
        )
        if dest:
            shutil.copy2(source, dest)
