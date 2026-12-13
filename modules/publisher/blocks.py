"""
Block editor widgets for the Publisher module.

Each block is a self-contained widget that knows how to:
  1. Display its content (text, image, video)
  2. Emit a signal when it's edited (so the parent can save drafts)
  3. Emit a signal to be deleted
  4. Emit a signal to move up/down
  5. Serialize itself to an NPF dict

The blocks do NOT know about Tumblr APIs or networking. They are pure UI.
"""

from pathlib import Path
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from PIL import Image
from PIL.ImageQt import ImageQt


class BaseBlockWidget(QFrame):
    """Shared behavior for all blocks (controls, signals)."""

    changed = Signal()
    delete_requested = Signal(object)  # passes self
    move_up_requested = Signal(object)
    move_down_requested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet("""
            BaseBlockWidget {
                background-color: #313244;
                border: 1px solid #45475a;
                border-radius: 6px;
            }
            BaseBlockWidget:hover {
                border: 1px solid #585b70;
            }
        """)
        
        self.main_layout = QHBoxLayout(self)
        self.main_layout.setContentsMargins(8, 8, 8, 8)
        
        # ── Content area (subclasses populate this) ──
        self.content_widget = QWidget()
        self.content_layout = QVBoxLayout(self.content_widget)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.addWidget(self.content_widget, stretch=1)
        
        # ── Controls (arrows, delete) ──
        controls = QWidget()
        controls.setFixedWidth(30)
        c_layout = QVBoxLayout(controls)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(4)
        
        up_btn = QPushButton("↑")
        up_btn.setFixedSize(24, 24)
        up_btn.setStyleSheet("QPushButton { font-weight: bold; padding: 0; background: #45475a; border-radius: 4px; }")
        up_btn.clicked.connect(lambda: self.move_up_requested.emit(self))
        
        down_btn = QPushButton("↓")
        down_btn.setFixedSize(24, 24)
        down_btn.setStyleSheet(up_btn.styleSheet())
        down_btn.clicked.connect(lambda: self.move_down_requested.emit(self))
        
        del_btn = QPushButton("✕")
        del_btn.setFixedSize(24, 24)
        del_btn.setStyleSheet("QPushButton { font-weight: bold; padding: 0; background: #f38ba8; color: #1e1e2e; border-radius: 4px; }")
        del_btn.clicked.connect(lambda: self.delete_requested.emit(self))
        
        c_layout.addWidget(up_btn)
        c_layout.addWidget(down_btn)
        c_layout.addStretch()
        c_layout.addWidget(del_btn)
        
        self.main_layout.addWidget(controls)

    def to_npf(self) -> dict:
        """Subclasses must override this."""
        raise NotImplementedError


class TextBlockWidget(BaseBlockWidget):
    """A block of plain text."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self.editor = QPlainTextEdit()
        self.editor.setPlainText(text)
        self.editor.setPlaceholderText("Write something...")
        self.editor.setMinimumHeight(60)
        self.editor.setStyleSheet("QPlainTextEdit { background: #1e1e2e; border: none; }")
        self.editor.textChanged.connect(self.changed.emit)
        self.content_layout.addWidget(self.editor)

    def to_npf(self) -> dict:
        return {"type": "text", "text": self.editor.toPlainText().strip()}


class ImageBlockWidget(BaseBlockWidget):
    """An image attachment."""

    def __init__(self, filepath: str, parent=None):
        super().__init__(parent)
        self.filepath = filepath
        self.media_identifier = "" # Set by the composer
        
        layout = QHBoxLayout()
        
        # Thumbnail
        thumb_label = QLabel()
        thumb_label.setFixedSize(64, 64)
        thumb_label.setStyleSheet("background-color: #11111b; border-radius: 4px;")
        try:
            img = Image.open(filepath)
            img.thumbnail((64, 64), Image.Resampling.LANCZOS)
            qimg = ImageQt(img.convert("RGBA"))
            thumb_label.setPixmap(QPixmap.fromImage(qimg))
        except Exception:
            thumb_label.setText("⚠️")
        layout.addWidget(thumb_label)
        
        # Info
        info_layout = QVBoxLayout()
        info_layout.setSpacing(2)
        name_label = QLabel(Path(filepath).name)
        name_label.setStyleSheet("font-weight: bold; color: #cdd6f4;")
        
        try:
            size_kb = Path(filepath).stat().st_size / 1024
            size_str = f"{size_kb:.1f} KB"
        except Exception:
            size_str = "Unknown size"
            
        meta_label = QLabel(f"Image · {size_str}")
        meta_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        
        info_layout.addWidget(name_label)
        info_layout.addWidget(meta_label)
        layout.addLayout(info_layout, stretch=1)
        
        self.content_layout.addLayout(layout)

    def to_npf(self) -> dict:
        # The NPFBuilder handles the actual multipart binding.
        return {"type": "image", "media": [{"identifier": self.media_identifier}]}