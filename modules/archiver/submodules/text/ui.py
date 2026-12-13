"""
Text sub-module UI — browse and search saved post text files.
"""

import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)


class TextWidget(QWidget):
    """Text tab with file list and content viewer."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text_dir: Path | None = None
        self._archiver = None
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

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search text files...")
        self.search_input.textChanged.connect(self._on_search)
        layout.addWidget(self.search_input)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.file_list = QListWidget()
        self.file_list.itemClicked.connect(self._on_file_selected)
        splitter.addWidget(self.file_list)

        self.content_view = QPlainTextEdit()
        self.content_view.setReadOnly(True)
        splitter.addWidget(self.content_view)

        splitter.setSizes([250, 550])
        layout.addWidget(splitter, stretch=1)

    def set_archiver(self, archiver):
        self._archiver = archiver

    def on_profile_changed(self, name: str):
        if not self._archiver:
            return
        output_dir = self._archiver.get_output_dir()
        if not output_dir:
            return
        self._text_dir = Path(output_dir) / "text"
        self.dir_label.setText(str(self._text_dir))
        self.refresh()

    def refresh(self):
        self.file_list.clear()
        self.content_view.clear()

        self.status_label.setText("⏳ Loading text files...")
        self.status_label.setStyleSheet("color: #f9e2af; font-size: 12px;")

        if not self._text_dir or not self._text_dir.exists():
            self.dir_label.setText("No text directory found")
            self.count_label.setText("")
            self.status_label.setText("📭 No text directory found")
            self.status_label.setStyleSheet("color: #6c7086; font-size: 12px;")
            return

        files = sorted(
            [
                f for f in self._text_dir.iterdir()
                if f.is_file() and f.suffix == ".txt"
            ],
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )

        self.count_label.setText(f"{len(files)} files")

        if not files:
            self.status_label.setText("📭 No text files found")
            self.status_label.setStyleSheet("color: #6c7086; font-size: 12px;")
            return

        self.status_label.setText(f"✅ Displaying {len(files)} text files")
        self.status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")

        for fp in files:
            item = QListWidgetItem(fp.stem)
            item.setData(Qt.ItemDataRole.UserRole, str(fp))
            self.file_list.addItem(item)

    def _on_file_selected(self, item: QListWidgetItem):
        filepath = item.data(Qt.ItemDataRole.UserRole)
        if filepath and os.path.exists(filepath):
            self.content_view.setPlainText(Path(filepath).read_text(encoding="utf-8"))

    def _on_search(self, query: str):
        q = query.lower()
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            item.setHidden(q not in item.text().lower())