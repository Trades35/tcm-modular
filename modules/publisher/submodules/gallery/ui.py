"""
Gallery sub-module for the Publisher.
Thumbnail grid with inline caption/tags editor and selective upload.
Supports drag-and-drop for images and videos.
Embeddable version — works inside the Automated System tab.
"""

import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from PIL import Image
from PIL.ImageQt import ImageQt

THUMB_SIZE = 120


class _ThumbnailFrame(QFrame):
    """Single thumbnail in the gallery grid. Supports images and videos."""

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
        if len(name) > 20:
            name = name[:17] + "..."
        name_label = QLabel(name)
        name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        name_label.setStyleSheet(
            "QLabel { color: #cdd6f4; font-size: 10px; background: none; }"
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


class GalleryPanel(QWidget):
    """
    Gallery with inline queue management.
    Left: scrollable thumbnail grid. Right: caption/tags editor + upload.
    Supports drag-and-drop for images and videos.
    Embeddable version — can be placed inside any container.
    """

    upload_requested = Signal(list)

    IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
    VIDEO_EXTS = {".mp4", ".webm", ".mov"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self._publisher = None
        self._thumbnails = []
        self._file_metadata = {}
        self._selected_file = None

        # ── Enable drag-and-drop on the panel ──────────────────
        self.setAcceptDrops(True)
        self._setup_ui()
        self._disable_child_drops()

    def _disable_child_drops(self):
        """Prevent child widgets from intercepting drops."""
        for w in (self.caption_edit, self.tags_edit,
                  self.bulk_caption_edit, self.bulk_tags_edit):
            w.setAcceptDrops(False)

    def _setup_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        container = QWidget()
        container.setStyleSheet(
            "QWidget#gallery_container { background-color: #11111b; border-radius: 6px; }"
        )
        container.setObjectName("gallery_container")

        layout = QHBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setStyleSheet(
            "QSplitter::handle { background-color: #313244; width: 2px; }"
        )

        # ── Left: Thumbnail grid ────────────────────────────────
        left = QWidget()
        left.setStyleSheet("QWidget { background-color: transparent; }")
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 8, 0)
        left_layout.setSpacing(6)

        # Toolbar
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(8)

        self.select_all_cb = QCheckBox("Select All")
        self.select_all_cb.setStyleSheet(
            "QCheckBox { color: #cdd6f4; spacing: 8px; }"
        )
        self.select_all_cb.toggled.connect(self._on_select_all)
        toolbar.addWidget(self.select_all_cb)

        self.selected_count_label = QLabel("0 selected")
        self.selected_count_label.setStyleSheet(
            "QLabel { color: #a6adc8; font-size: 12px; background: none; }"
        )
        toolbar.addWidget(self.selected_count_label)
        toolbar.addStretch()

        self.upload_selected_btn = QPushButton("📤 Upload Selected")
        self.upload_selected_btn.setObjectName("primaryButton")
        self.upload_selected_btn.setMinimumWidth(150)
        self.upload_selected_btn.setMinimumHeight(32)
        self.upload_selected_btn.setStyleSheet(
            "QPushButton#primaryButton { background-color: #cba6f7; color: #1e1e2e; "
            "border-radius: 6px; padding: 6px 14px; font-weight: bold; }"
            "QPushButton#primaryButton:hover { background-color: #f5c2e7; }"
            "QPushButton#primaryButton:disabled { background-color: #45475a; color: #6c7086; }"
        )
        self.upload_selected_btn.clicked.connect(self._on_upload_selected)
        self.upload_selected_btn.setEnabled(False)
        toolbar.addWidget(self.upload_selected_btn)

        left_layout.addLayout(toolbar)

        # Scrollable grid
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet(
            "QScrollArea { background-color: transparent; border: none; }"
            "QScrollArea > QWidget > QWidget { background-color: transparent; }"
        )

        self.grid_container = QWidget()
        self.grid_container.setStyleSheet("QWidget { background-color: transparent; }")
        self.grid = QGridLayout(self.grid_container)
        self.grid.setSpacing(10)
        self.grid.setContentsMargins(0, 4, 0, 0)
        self.grid.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
        )

        self.scroll.setWidget(self.grid_container)
        left_layout.addWidget(self.scroll, stretch=1)

        splitter.addWidget(left)

        # ── Right: Editor ───────────────────────────────────────
        right = QWidget()
        right.setMaximumWidth(300)
        right.setStyleSheet("QWidget { background-color: transparent; }")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 0, 0, 0)
        right_layout.setSpacing(8)

        # File info
        info_group = QGroupBox("Selected File")
        info_layout = QVBoxLayout(info_group)
        self.file_name_label = QLabel("No file selected")
        self.file_name_label.setWordWrap(True)
        self.file_name_label.setStyleSheet(
            "QLabel { color: #a6adc8; font-size: 11px; background: none; }"
        )
        info_layout.addWidget(self.file_name_label)

        self.file_type_label = QLabel("")
        self.file_type_label.setStyleSheet(
            "QLabel { color: #6c7086; font-size: 10px; background: none; }"
        )
        info_layout.addWidget(self.file_type_label)
        right_layout.addWidget(info_group)

        # Caption
        caption_group = QGroupBox("Caption")
        caption_layout = QVBoxLayout(caption_group)
        self.caption_edit = QPlainTextEdit()
        self.caption_edit.setPlaceholderText("Caption for this file...")
        self.caption_edit.setMaximumHeight(100)
        self.caption_edit.setEnabled(False)
        self.caption_edit.textChanged.connect(self._on_caption_changed)
        caption_layout.addWidget(self.caption_edit)
        right_layout.addWidget(caption_group)

        # Tags
        tags_group = QGroupBox("Tags")
        tags_layout = QVBoxLayout(tags_group)
        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText("tag1, tag2, tag3...")
        self.tags_edit.setEnabled(False)
        self.tags_edit.textChanged.connect(self._on_tags_changed)
        tags_layout.addWidget(self.tags_edit)
        right_layout.addWidget(tags_group)

        # Bulk apply
        bulk_group = QGroupBox("Apply to Selected")
        bulk_layout = QVBoxLayout(bulk_group)

        bulk_caption_row = QHBoxLayout()
        self.bulk_caption_edit = QPlainTextEdit()
        self.bulk_caption_edit.setPlaceholderText("Caption for all selected...")
        self.bulk_caption_edit.setMaximumHeight(60)
        bulk_caption_row.addWidget(self.bulk_caption_edit)
        self.apply_caption_btn = QPushButton("Apply")
        self.apply_caption_btn.clicked.connect(self._on_apply_caption)
        self.apply_caption_btn.setEnabled(False)
        bulk_caption_row.addWidget(self.apply_caption_btn)
        bulk_layout.addLayout(bulk_caption_row)

        bulk_tags_row = QHBoxLayout()
        self.bulk_tags_edit = QLineEdit()
        self.bulk_tags_edit.setPlaceholderText("Tags for all selected...")
        bulk_tags_row.addWidget(self.bulk_tags_edit)
        self.apply_tags_btn = QPushButton("Apply")
        self.apply_tags_btn.clicked.connect(self._on_apply_tags)
        self.apply_tags_btn.setEnabled(False)
        bulk_tags_row.addWidget(self.apply_tags_btn)
        bulk_layout.addLayout(bulk_tags_row)

        right_layout.addWidget(bulk_group)
        right_layout.addStretch()

        splitter.addWidget(right)
        splitter.setSizes([500, 300])

        layout.addWidget(splitter)
        outer.addWidget(container)

    # ═══════════════════════════════════════════════════════════════
    # DRAG AND DROP
    # ═══════════════════════════════════════════════════════════════

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not event.mimeData().hasUrls():
            return

        all_exts = self.IMAGE_EXTS | self.VIDEO_EXTS
        dropped = []
        for url in event.mimeData().urls():
            if not url.isLocalFile():
                continue
            fp = Path(url.toLocalFile())
            if fp.is_dir():
                for root, _, filenames in os.walk(fp):
                    for fname in filenames:
                        f2 = Path(root) / fname
                        if f2.suffix.lower() in all_exts:
                            dropped.append(f2)
            elif fp.suffix.lower() in all_exts:
                dropped.append(fp)

        if dropped:
            self._add_files(dropped)
        event.acceptProposedAction()

    # ═══════════════════════════════════════════════════════════════
    # PUBLIC
    # ═══════════════════════════════════════════════════════════════

    def set_publisher(self, publisher):
        self._publisher = publisher

    def load_directory(self, directory: str):
        """Load all images and videos from a directory and its subfolders recursively."""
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

        if files:
            self._add_files(files)

    def _add_files(self, files):
        """Add thumbnails for the given files without clearing existing ones."""
        columns = 4
        start_index = len(self._thumbnails)
        for i, fp in enumerate(files, start=start_index):
            filepath = str(fp)
            if filepath in self._file_metadata:
                continue  # already present
            is_video = fp.suffix.lower() in self.VIDEO_EXTS
            thumb = _ThumbnailFrame(filepath, is_video=is_video)
            thumb.clicked.connect(self._on_thumbnail_clicked)
            self._thumbnails.append(thumb)
            self._file_metadata[filepath] = {"caption": "", "tags": ""}

            row = i // columns
            col = i % columns
            self.grid.addWidget(thumb, row, col)

        self._update_selected_count()

    def clear(self):
        """Remove all thumbnails and reset state."""
        self._thumbnails = []
        self._file_metadata = {}
        self._selected_file = None
        self.file_name_label.setText("No file selected")
        self.file_type_label.setText("")
        self.caption_edit.setEnabled(False)
        self.tags_edit.setEnabled(False)
        self.caption_edit.clear()
        self.tags_edit.clear()

        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        self._update_selected_count()

    def append_log(self, level: str, message: str):
        """Compatibility with log broadcasting — no-op here."""
        pass

    def refresh(self):
        """Refresh selection state."""
        self._update_selected_count()

    def get_selected_items(self) -> list:
        """Return list of (filepath, caption, tags) for selected files."""
        items = []
        for thumb in self._thumbnails:
            if thumb.selected:
                filepath = thumb.filepath
                meta = self._file_metadata.get(filepath, {})
                items.append((
                    filepath,
                    meta.get("caption", ""),
                    meta.get("tags", ""),
                ))
        return items

    # ═══════════════════════════════════════════════════════════════
    # INTERNAL
    # ═══════════════════════════════════════════════════════════════

    def _on_thumbnail_clicked(self, filepath: str):
        """Toggle selection and show metadata."""
        for thumb in self._thumbnails:
            if thumb.filepath == filepath:
                thumb.selected = not thumb.selected
                break

        self._selected_file = filepath
        fp = Path(filepath)
        self.file_name_label.setText(fp.name)

        if fp.suffix.lower() in (".mp4", ".webm", ".mov"):
            self.file_type_label.setText("🎬 Video file — captions/tags optional")
        else:
            self.file_type_label.setText("🖼️ Image file")

        self.caption_edit.setEnabled(True)
        self.tags_edit.setEnabled(True)

        meta = self._file_metadata.get(filepath, {"caption": "", "tags": ""})
        self.caption_edit.blockSignals(True)
        self.caption_edit.setPlainText(meta.get("caption", ""))
        self.caption_edit.blockSignals(False)
        self.tags_edit.blockSignals(True)
        self.tags_edit.setText(meta.get("tags", ""))
        self.tags_edit.blockSignals(False)

        self._update_selected_count()

    def _on_caption_changed(self):
        if self._selected_file and self._selected_file in self._file_metadata:
            self._file_metadata[self._selected_file]["caption"] = (
                self.caption_edit.toPlainText()
            )

    def _on_tags_changed(self):
        if self._selected_file and self._selected_file in self._file_metadata:
            self._file_metadata[self._selected_file]["tags"] = (
                self.tags_edit.text()
            )

    def _on_select_all(self, checked: bool):
        for thumb in self._thumbnails:
            thumb.selected = checked
        self._update_selected_count()

    def _on_apply_caption(self):
        caption = self.bulk_caption_edit.toPlainText()
        for thumb in self._thumbnails:
            if thumb.selected:
                filepath = thumb.filepath
                if filepath not in self._file_metadata:
                    self._file_metadata[filepath] = {"caption": "", "tags": ""}
                self._file_metadata[filepath]["caption"] = caption

        if self._selected_file and any(
            t.filepath == self._selected_file and t.selected
            for t in self._thumbnails
        ):
            self.caption_edit.blockSignals(True)
            self.caption_edit.setPlainText(caption)
            self.caption_edit.blockSignals(False)

    def _on_apply_tags(self):
        tags = self.bulk_tags_edit.text()
        for thumb in self._thumbnails:
            if thumb.selected:
                filepath = thumb.filepath
                if filepath not in self._file_metadata:
                    self._file_metadata[filepath] = {"caption": "", "tags": ""}
                self._file_metadata[filepath]["tags"] = tags

        if self._selected_file and any(
            t.filepath == self._selected_file and t.selected
            for t in self._thumbnails
        ):
            self.tags_edit.blockSignals(True)
            self.tags_edit.setText(tags)
            self.tags_edit.blockSignals(False)

    def _update_selected_count(self):
        count = sum(1 for t in self._thumbnails if t.selected)
        self.selected_count_label.setText(f"{count} selected")
        self.upload_selected_btn.setEnabled(count > 0)
        self.apply_caption_btn.setEnabled(count > 0)
        self.apply_tags_btn.setEnabled(count > 0)

    def _on_upload_selected(self):
        items = self.get_selected_items()
        if items:
            self.upload_requested.emit(items)
        else:
            QMessageBox.information(
                self, "No Selection", "No files selected for upload."
            )