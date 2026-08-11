"""
Simplified Gallery for Automator — thumbnails with selection only.
No editor, no toolbar — just the grid.
"""

import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from PIL import Image
from PIL.ImageQt import ImageQt

THUMB_SIZE = 100


class _ThumbnailFrame(QFrame):
    """Single thumbnail in the gallery grid."""

    clicked = Signal(str)

    def __init__(self, filepath: str, is_video: bool = False, parent=None):
        super().__init__(parent)
        self.filepath = filepath
        self.is_video = is_video
        self._selected = False
        self.setFixedSize(THUMB_SIZE + 16, THUMB_SIZE + 40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._build()

    def _build(self):
        self.setStyleSheet(
            "_ThumbnailFrame { background-color: #313244; border-radius: 6px; padding: 4px; }"
            "_ThumbnailFrame:hover { background-color: #45475a; }"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        self.img_label = QLabel()
        self.img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_label.setFixedSize(THUMB_SIZE, THUMB_SIZE)
        self.img_label.setStyleSheet(
            "QLabel { background-color: #11111b; border-radius: 4px; }"
        )

        if self.is_video:
            self.img_label.setText("🎬\nVIDEO")
            self.img_label.setStyleSheet(
                "QLabel { background-color: #1e1e2e; border-radius: 4px; "
                "color: #cba6f7; font-size: 18px; font-weight: bold; }"
            )
        else:
            try:
                img = Image.open(self.filepath)
                img.thumbnail((THUMB_SIZE, THUMB_SIZE), Image.Resampling.LANCZOS)
                qimg = ImageQt(img.convert("RGBA"))
                self.img_label.setPixmap(QPixmap.fromImage(qimg))
            except Exception:
                self.img_label.setText("⚠️")

        layout.addWidget(self.img_label, alignment=Qt.AlignmentFlag.AlignCenter)

        name = Path(self.filepath).name
        if len(name) > 18:
            name = name[:15] + "..."
        name_label = QLabel(name)
        name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        name_label.setStyleSheet(
            "QLabel { color: #cdd6f4; font-size: 9px; background: none; }"
        )
        layout.addWidget(name_label)

    @property
    def selected(self) -> bool:
        return self._selected

    @selected.setter
    def selected(self, value: bool):
        self._selected = value
        if value:
            self.setStyleSheet(
                "_ThumbnailFrame { background-color: #cba6f7; border-radius: 6px; "
                "border: 2px solid #f5c2e7; padding: 4px; }"
            )
        else:
            self.setStyleSheet(
                "_ThumbnailFrame { background-color: #313244; border-radius: 6px; padding: 4px; }"
                "_ThumbnailFrame:hover { background-color: #45475a; }"
            )

    def mousePressEvent(self, event):
        self.clicked.emit(self.filepath)
        super().mousePressEvent(event)


class SimpleGallery(QWidget):
    """
    Simplified gallery — just thumbnails with selection.
    No editor, no toolbar — designed for the Automator.
    """

    selection_changed = Signal(list)  # Emits list of selected filepaths

    IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
    VIDEO_EXTS = {".mp4", ".webm", ".mov"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self._thumbnails = []
        self._selected_files = []
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet(
            "QScrollArea { background-color: transparent; border: none; }"
        )

        self.grid_container = QWidget()
        self.grid_container.setStyleSheet("QWidget { background-color: transparent; }")
        self.grid = QGridLayout(self.grid_container)
        self.grid.setSpacing(8)
        self.grid.setContentsMargins(4, 4, 4, 4)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

        self.scroll.setWidget(self.grid_container)
        layout.addWidget(self.scroll)

    def load_directory(self, directory: str):
        """Load all images and videos from a directory recursively."""
        self.clear()

        qdir = Path(directory)
        if not qdir.exists():
            return

        all_exts = self.IMAGE_EXTS | self.VIDEO_EXTS

        files = []
        for root, dirs, filenames in os.walk(qdir):
            for fname in filenames:
                fp = Path(root) / fname
                if fp.is_file() and fp.suffix.lower() in all_exts:
                    files.append(fp)

        files.sort(key=lambda f: f.stat().st_mtime, reverse=True)

        columns = 4
        for i, fp in enumerate(files):
            is_video = fp.suffix.lower() in self.VIDEO_EXTS
            thumb = _ThumbnailFrame(str(fp), is_video=is_video)
            thumb.clicked.connect(self._on_thumbnail_clicked)
            self._thumbnails.append(thumb)

            row = i // columns
            col = i % columns
            self.grid.addWidget(thumb, row, col)

    def clear(self):
        """Remove all thumbnails."""
        self._thumbnails = []
        self._selected_files = []

        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        self.selection_changed.emit([])

    def get_selected_files(self) -> list:
        """Return list of selected filepaths."""
        return [thumb.filepath for thumb in self._thumbnails if thumb.selected]

    def _on_thumbnail_clicked(self, filepath: str):
        """Toggle selection."""
        for thumb in self._thumbnails:
            if thumb.filepath == filepath:
                thumb.selected = not thumb.selected
                break

        selected = self.get_selected_files()
        self.selection_changed.emit(selected)

    def refresh(self):
        """Refresh the current view."""
        pass