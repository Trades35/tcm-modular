"""
Log panel — colored log display with auto-scroll and level filtering.
"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class LogPanel(QWidget):
    """Scrollable colored log display."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._publisher = None
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        # Controls
        controls = QHBoxLayout()

        self.auto_scroll_cb = QCheckBox("Auto-scroll")
        self.auto_scroll_cb.setChecked(True)
        controls.addWidget(self.auto_scroll_cb)

        controls.addWidget(QLabel("Level:"))
        self.level_combo = QComboBox()
        self.level_combo.addItems(["DEBUG", "INFO", "WARNING", "ERROR"])
        self.level_combo.setCurrentText("INFO")
        self.level_combo.currentTextChanged.connect(self._on_level_changed)
        controls.addWidget(self.level_combo)

        controls.addStretch()

        clear_btn = QPushButton("Clear")
        clear_btn.clicked.connect(self.clear)
        controls.addWidget(clear_btn)

        layout.addLayout(controls)

        # Log display
        self.log_edit = QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        self.log_edit.setMaximumBlockCount(10000)
        layout.addWidget(self.log_edit, stretch=1)

    def set_publisher(self, publisher):
        self._publisher = publisher

    def append_log(self, level: str, message: str):
        """Append a colored log message. Called by Publisher.log_to_all()."""
        # Filter by level
        min_level = self.level_combo.currentText()
        level_order = {"DEBUG": 0, "INFO": 1, "WARNING": 2, "ERROR": 3}
        if level_order.get(level.upper(), 0) < level_order.get(min_level, 1):
            return

        colors = {
            "DEBUG": QColor("#6c7086"),
            "INFO": QColor("#a6e3a1"),
            "WARNING": QColor("#f9e2af"),
            "ERROR": QColor("#f38ba8"),
        }
        color = colors.get(level.upper(), QColor("#cdd6f4"))

        fmt = QTextCharFormat()
        fmt.setForeground(color)

        cursor = self.log_edit.textCursor()
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(f"[{level.upper():7s}] {message}\n", fmt)

        if self.auto_scroll_cb.isChecked():
            self.log_edit.ensureCursorVisible()

    def clear(self):
        """Clear the log display."""
        self.log_edit.clear()

    def _on_level_changed(self, level: str):
        """Level filter changed — log edit keeps existing content, future messages filtered."""
        pass