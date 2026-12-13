"""
Composer pane for the Publisher module.

Holds the list of editable blocks, the metadata panel (tags, state,
mature labels), and the "Post" button.
"""

import mimetypes
import uuid
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from modules.publisher.blocks import TextBlockWidget, ImageBlockWidget
from modules.publisher.npf import NPFBuilder


class ComposerPane(QWidget):
    """The main editing surface for a single post."""

    post_requested = Signal(dict, dict)  # (payload, media_files_dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._blocks: list = []
        self._media_files: dict[str, str] = {} # identifier -> local_path
        self._setup_ui()

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        # ── Left: ordered NPF content blocks ─────────────────────
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)

        title_row = QHBoxLayout()
        title_row.addWidget(QLabel("Title:"))
        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("Post title (optional)")
        title_row.addWidget(self.title_input, stretch=1)
        left_layout.addLayout(title_row)

        content_header = QHBoxLayout()
        heading = QVBoxLayout()
        content_title = QLabel("Post content")
        content_title.setStyleSheet("font-size: 15px; font-weight: 600; color: #cba6f7;")
        content_help = QLabel("Text and images become ordered blocks in your Tumblr post.")
        content_help.setStyleSheet("color: #a6adc8; font-size: 11px;")
        heading.addWidget(content_title)
        heading.addWidget(content_help)
        content_header.addLayout(heading)
        content_header.addStretch()
        self.block_count_label = QLabel("0 blocks")
        self.block_count_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        content_header.addWidget(self.block_count_label)
        left_layout.addLayout(content_header)

        toolbar = QHBoxLayout()
        self.add_text_btn = QPushButton("＋ Add Text Block")
        self.add_text_btn.setObjectName("primaryButton")
        self.add_text_btn.clicked.connect(self.add_text_block)
        toolbar.addWidget(self.add_text_btn)

        self.add_image_btn = QPushButton("＋ Add Image Block")
        self.add_image_btn.clicked.connect(self._add_image_dialog)
        toolbar.addWidget(self.add_image_btn)
        toolbar.addStretch()
        left_layout.addLayout(toolbar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea { border: none; background-color: #1e1e2e; border-radius: 8px; }")

        self.block_stack = QStackedWidget()
        self.empty_page = QWidget()
        empty_page_layout = QVBoxLayout(self.empty_page)
        empty_page_layout.setContentsMargins(24, 24, 24, 24)
        empty_page_layout.addStretch()

        empty_card = QFrame()
        empty_card.setMaximumWidth(520)
        empty_card.setStyleSheet(
            "QFrame { background: #242436; border: 1px solid #45475a; border-radius: 12px; }"
        )
        empty_card_layout = QVBoxLayout(empty_card)
        empty_card_layout.setContentsMargins(28, 28, 28, 28)
        empty_card_layout.setSpacing(10)
        empty_icon = QLabel("✍️")
        empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_icon.setStyleSheet("font-size: 30px; border: none; background: transparent;")
        empty_title = QLabel("Start building your post")
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_title.setStyleSheet("font-size: 18px; font-weight: 600; color: #cdd6f4; border: none; background: transparent;")
        empty_copy = QLabel(
            "Add text and images as separate blocks. Use the arrows on each block to set the order Tumblr will show them."
        )
        empty_copy.setWordWrap(True)
        empty_copy.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_copy.setStyleSheet("color: #a6adc8; font-size: 12px; border: none; background: transparent;")
        empty_card_layout.addWidget(empty_icon)
        empty_card_layout.addWidget(empty_title)
        empty_card_layout.addWidget(empty_copy)
        empty_page_layout.addWidget(empty_card, alignment=Qt.AlignmentFlag.AlignHCenter)
        empty_page_layout.addStretch()

        self.blocks_container = QWidget()
        self.blocks_layout = QVBoxLayout(self.blocks_container)
        self.blocks_layout.setContentsMargins(10, 10, 10, 10)
        self.blocks_layout.setSpacing(8)
        self.blocks_layout.addStretch()

        self.block_stack.addWidget(self.empty_page)
        self.block_stack.addWidget(self.blocks_container)
        self.scroll.setWidget(self.block_stack)
        left_layout.addWidget(self.scroll, stretch=1)
        layout.addWidget(left, stretch=1)

        # ── Right: metadata and post actions ─────────────────────
        right = QWidget()
        right.setFixedWidth(286)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(10)

        state_group = QGroupBox("Post Options")
        state_form = QFormLayout(state_group)
        self.state_combo = QComboBox()
        self.state_combo.addItem("Queue", "queue")
        self.state_combo.addItem("Draft", "draft")
        self.state_combo.addItem("Publish Now", "published")
        state_form.addRow("State:", self.state_combo)
        self.state_hint = QLabel()
        self.state_hint.setWordWrap(True)
        self.state_hint.setStyleSheet("color: #a6adc8; font-size: 11px;")
        state_form.addRow("", self.state_hint)
        self.state_combo.currentIndexChanged.connect(self._update_post_state)
        right_layout.addWidget(state_group)

        mature_group = QGroupBox("Content Labels")
        mature_layout = QVBoxLayout(mature_group)
        self.mature_combo = QComboBox()
        self.mature_combo.addItem("For Everyone", "safe")
        self.mature_combo.addItem("Mature (18+)", "adult")
        self.mature_combo.currentIndexChanged.connect(self._on_mature_changed)
        mature_layout.addWidget(self.mature_combo)

        self.drug_cb = QCheckBox("Drug and alcohol addiction")
        self.violence_cb = QCheckBox("Violence")
        self.sexual_cb = QCheckBox("Sexual themes")
        for checkbox in (self.drug_cb, self.violence_cb, self.sexual_cb):
            checkbox.setEnabled(False)
            mature_layout.addWidget(checkbox)
        right_layout.addWidget(mature_group)

        tags_group = QGroupBox("Tags")
        tags_layout = QVBoxLayout(tags_group)
        self.tags_input = QLineEdit()
        self.tags_input.setPlaceholderText("tag1, tag2, tag3")
        tags_layout.addWidget(self.tags_input)
        right_layout.addWidget(tags_group)

        right_layout.addStretch()

        self.post_btn = QPushButton()
        self.post_btn.setObjectName("primaryButton")
        self.post_btn.setMinimumHeight(42)
        self.post_btn.clicked.connect(self._on_post_clicked)
        right_layout.addWidget(self.post_btn)

        self.clear_btn = QPushButton("Clear Post")
        self.clear_btn.clicked.connect(self.clear_composer)
        right_layout.addWidget(self.clear_btn)

        layout.addWidget(right)
        self._update_editor_state()
        self._update_post_state()

    # ═══════════════════════════════════════════════════════════════
    # BLOCK MANAGEMENT
    # ═══════════════════════════════════════════════════════════════

    def add_text_block(self, *args):
        """Add a new text block. Accepts *args so PySide's clicked(bool) doesn't break it."""
        block = TextBlockWidget("")
        self._connect_block(block)
        self._insert_block_widget(block)

    def add_image_block(self, filepath: str):
        block = ImageBlockWidget(filepath)
        self._connect_block(block)
        
        # Generate a unique identifier for the multipart upload
        identifier = f"media_{uuid.uuid4().hex[:8]}"
        self._media_files[identifier] = filepath
        block.media_identifier = identifier
        
        self._insert_block_widget(block)

    def _add_image_dialog(self, *args):
        """Open file picker. Accepts *args so PySide's clicked(bool) doesn't break it."""
        filepath, _ = QFileDialog.getOpenFileName(
            self, "Select Image", "", "Images (*.jpg *.jpeg *.png *.gif *.webp)"
        )
        if filepath:
            self.add_image_block(filepath)

    def _insert_block_widget(self, block):
        self._blocks.append(block)
        self.blocks_layout.insertWidget(self.blocks_layout.count() - 1, block)
        self.block_stack.setCurrentWidget(self.blocks_container)
        self._update_editor_state()
        self.scroll.ensureWidgetVisible(block)

    def _connect_block(self, block):
        block.delete_requested.connect(self._remove_block)
        block.move_up_requested.connect(self._move_block_up)
        block.move_down_requested.connect(self._move_block_down)

    def _remove_block(self, block):
        if block in self._blocks:
            if hasattr(block, "media_identifier"):
                self._media_files.pop(block.media_identifier, None)
            self._blocks.remove(block)
            self.blocks_layout.removeWidget(block)
            block.deleteLater()
            self._update_editor_state()

    def _move_block_up(self, block):
        idx = self._blocks.index(block)
        if idx > 0:
            self._blocks.insert(idx - 1, self._blocks.pop(idx))
            self._rebuild_layout()

    def _move_block_down(self, block):
        idx = self._blocks.index(block)
        if idx < len(self._blocks) - 1:
            self._blocks.insert(idx + 1, self._blocks.pop(idx))
            self._rebuild_layout()

    def _rebuild_layout(self):
        for i in reversed(range(self.blocks_layout.count() - 1)):
            self.blocks_layout.takeAt(i)
        for block in self._blocks:
            self.blocks_layout.insertWidget(self.blocks_layout.count() - 1, block)

    def draft_data(self) -> dict:
        """Return the current editor contents in a local-draft format."""
        blocks = []
        for block in self._blocks:
            if isinstance(block, TextBlockWidget):
                blocks.append({"type": "text", "text": block.editor.toPlainText()})
            elif isinstance(block, ImageBlockWidget):
                blocks.append({
                    "type": "image",
                    "media": [{"identifier": block.media_identifier}],
                })
        return {
            "title": self.title_input.text(),
            "body_blocks": blocks,
            "tags": self.tags_input.text(),
            "state": self.state_combo.currentData(),
            "mature_label": self.mature_combo.currentData(),
            "mature_sub_labels": self._get_mature_sub_labels(),
            "media_identifiers": dict(self._media_files),
        }

    def load_draft(self, draft: dict) -> list[str]:
        """Restore a saved local draft without changing the NPF posting path."""
        self.clear_composer()
        self.title_input.setText(draft.get("title", ""))
        self.tags_input.setText(draft.get("tags", ""))

        state_index = self.state_combo.findData(draft.get("state", "queue"))
        if state_index >= 0:
            self.state_combo.setCurrentIndex(state_index)
        mature_index = self.mature_combo.findData(draft.get("mature_label", "safe"))
        if mature_index >= 0:
            self.mature_combo.setCurrentIndex(mature_index)
        labels = set(draft.get("mature_sub_labels", []))
        self.drug_cb.setChecked("drugs" in labels)
        self.violence_cb.setChecked("violence" in labels)
        self.sexual_cb.setChecked("sexual" in labels)

        media_paths = draft.get("media_identifiers", {}) or {}
        missing_files = []
        for saved_block in draft.get("body_blocks", []) or []:
            if saved_block.get("type") == "text":
                text_block = TextBlockWidget(saved_block.get("text", ""))
                self._connect_block(text_block)
                self._insert_block_widget(text_block)
            elif saved_block.get("type") == "image":
                media = saved_block.get("media", [])
                if isinstance(media, dict):
                    media = [media]
                identifier = media[0].get("identifier", "") if media else ""
                filepath = media_paths.get(identifier)
                if not filepath:
                    missing_files.append(f"Image block {len(missing_files) + 1} has no saved file path")
                    continue
                image_block = ImageBlockWidget(filepath)
                image_block.media_identifier = identifier or f"media_{uuid.uuid4().hex[:8]}"
                self._media_files[image_block.media_identifier] = filepath
                self._connect_block(image_block)
                self._insert_block_widget(image_block)
                if not Path(filepath).is_file():
                    missing_files.append(Path(filepath).name)
        return missing_files

    def clear_composer(self, *args):
        """Clear all blocks and fields. Accepts *args for button signal."""
        for block in list(self._blocks):
            self._remove_block(block)
        self._blocks.clear()
        self._media_files.clear()
        self.title_input.clear()
        self.tags_input.clear()
        self.state_combo.setCurrentIndex(0)
        self.mature_combo.setCurrentIndex(0)
        for checkbox in (self.drug_cb, self.violence_cb, self.sexual_cb):
            checkbox.setChecked(False)
        self._update_editor_state()

    # ═══════════════════════════════════════════════════════════════
    # METADATA & POSTING
    # ═══════════════════════════════════════════════════════════════

    def _update_editor_state(self):
        count = len(self._blocks)
        self.block_count_label.setText(f"{count} block" + ("s" if count != 1 else ""))
        self.block_stack.setCurrentWidget(self.blocks_container if count else self.empty_page)

    def refresh_post_button_label(self):
        labels = {
            "queue": "📤 Queue on Tumblr",
            "draft": "📝 Save Tumblr Draft",
            "published": "🚀 Publish Now",
        }
        self.post_btn.setText(labels.get(self.state_combo.currentData(), "📤 Send to Tumblr"))

    def _update_post_state(self, *_args):
        state = self.state_combo.currentData()
        hints = {
            "queue": "Tumblr will add this post to your queue.",
            "draft": "Save this post as a draft in Tumblr.",
            "published": "Publish this post to the selected blog now.",
        }
        self.state_hint.setText(hints.get(state, "Choose how Tumblr should handle this post."))
        self.refresh_post_button_label()

    def _on_mature_changed(self):
        is_adult = self.mature_combo.currentData() == "adult"
        self.drug_cb.setEnabled(is_adult)
        self.violence_cb.setEnabled(is_adult)
        self.sexual_cb.setEnabled(is_adult)

    def _get_mature_sub_labels(self) -> list[str]:
        opts = []
        if self.drug_cb.isChecked(): opts.append("drugs")
        if self.violence_cb.isChecked(): opts.append("violence")
        if self.sexual_cb.isChecked(): opts.append("sexual")
        return opts

    def _on_post_clicked(self):
        if not self._blocks:
            QMessageBox.warning(self, "Empty Post", "Add some content before posting.")
            return

        builder = NPFBuilder()
        
        title = self.title_input.text().strip()
        if title:
            builder.add_text(title)

        media_files = {}
        missing_images = []
        
        for block in self._blocks:
            if isinstance(block, TextBlockWidget):
                text = block.editor.toPlainText().strip()
                if text:
                    builder.add_text(text)
            elif isinstance(block, ImageBlockWidget):
                ident = block.media_identifier
                filepath = self._media_files.get(ident)
                if filepath and Path(filepath).is_file():
                    mime = mimetypes.guess_type(filepath)[0] or "image/jpeg"
                    builder.add_media(identifier=ident, mime_type=mime, is_video=False)
                    media_files[ident] = filepath
                else:
                    missing_images.append(Path(filepath).name if filepath else "An image block has no file")

        if missing_images:
            QMessageBox.warning(
                self,
                "Image files unavailable",
                "Restore or remove these image blocks before posting:\n\n" + "\n".join(missing_images),
            )
            return

        tags = [t.strip() for t in self.tags_input.text().split(",") if t.strip()]
        builder.set_tags(tags)
        builder.set_state(self.state_combo.currentData())
        
        mature_val = self.mature_combo.currentData()
        if mature_val == "adult":
            builder.set_mature_label("adult")
            builder.set_mature_sub_labels(self._get_mature_sub_labels())

        error = builder.validate()
        if error:
            QMessageBox.warning(self, "Invalid Post", error)
            return

        payload = builder.build()
        self.post_requested.emit(payload, media_files)