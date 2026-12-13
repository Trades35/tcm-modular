"""
Publisher UI — the main container for the Publisher module.

Includes the blog selector, the composer pane, and the saved drafts list.
"""

import logging
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.config import get_config
from core.paths import app_data_dir
from modules.publisher.composer import ComposerPane
from modules.publisher.database import PublisherDatabase
from modules.publisher.service import PublisherService
from modules.publisher.worker import PostWorker

logger = logging.getLogger(__name__)


class PublisherWidget(QWidget):
    """Publisher container — blog selector, composer, and drafts."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self.worker = None
        self._loaded_draft_id = None
        self._draft_snapshot = None
        
        # Initialize Drafts DB
        db_path = app_data_dir() / "publisher_drafts.db"
        self.db = PublisherDatabase(db_path)
        
        self._setup_ui()
        self._load_blog_list()
        self._load_drafts()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # ── Top Bar (Blog Selector) ──────────────────────────────
        top_bar = QWidget()
        top_bar.setStyleSheet("background-color: #181825; border-radius: 6px;")
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(12, 8, 12, 8)

        top_layout.addWidget(QLabel("📤 Post to:"))
        self.blog_combo = QComboBox()
        self.blog_combo.setMinimumWidth(200)
        top_layout.addWidget(self.blog_combo)
        
        refresh_btn = QPushButton("🔄 Refresh Blogs")
        refresh_btn.clicked.connect(self._load_blog_list)
        top_layout.addWidget(refresh_btn)
        top_layout.addStretch()
        self.draft_status = QLabel("New post")
        self.draft_status.setStyleSheet("color: #a6adc8; font-size: 11px;")
        top_layout.addWidget(self.draft_status)
        self.new_draft_btn = QPushButton("＋ New Post")
        self.new_draft_btn.clicked.connect(self._new_post)
        top_layout.addWidget(self.new_draft_btn)
        self.save_draft_btn = QPushButton("💾 Save Draft")
        self.save_draft_btn.clicked.connect(self._save_draft)
        top_layout.addWidget(self.save_draft_btn)

        layout.addWidget(top_bar)

        # ── Splitter: Composer | Drafts Sidebar ──────────────────
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Composer
        self.composer = ComposerPane()
        self.composer.post_requested.connect(self._on_post_requested)
        splitter.addWidget(self.composer)

        # Drafts Sidebar
        sidebar = QWidget()
        sidebar.setMaximumWidth(250)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        
        sidebar_layout.addWidget(QLabel("<b>📝 Saved Drafts</b>"))
        self.draft_count = QLabel("0 drafts")
        sidebar_layout.addWidget(self.draft_count)

        self.drafts_stack = QStackedWidget()
        self.drafts_list = QListWidget()
        self.drafts_list.itemDoubleClicked.connect(self._on_draft_double_clicked)
        self.drafts_list.setStyleSheet("QListWidget { background-color: #1e1e2e; border-radius: 6px; }")
        self.drafts_empty = QLabel("No saved drafts yet.\nSave a post to come back to it later.")
        self.drafts_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.drafts_empty.setWordWrap(True)
        self.drafts_empty.setStyleSheet("color: #a6adc8; padding: 18px; background: #1e1e2e; border-radius: 6px;")
        self.drafts_stack.addWidget(self.drafts_list)
        self.drafts_stack.addWidget(self.drafts_empty)
        sidebar_layout.addWidget(self.drafts_stack, stretch=1)

        self.open_draft_btn = QPushButton("Open Selected Draft")
        self.open_draft_btn.setEnabled(False)
        self.open_draft_btn.clicked.connect(self._open_selected_draft)
        sidebar_layout.addWidget(self.open_draft_btn)

        self.delete_draft_btn = QPushButton("Delete Selected Draft")
        self.delete_draft_btn.setEnabled(False)
        self.delete_draft_btn.clicked.connect(self._on_delete_draft)
        self.drafts_list.currentItemChanged.connect(self._on_draft_selection_changed)
        self.blog_combo.currentIndexChanged.connect(lambda _: self._load_drafts())
        sidebar_layout.addWidget(self.delete_draft_btn)

        splitter.addWidget(sidebar)
        splitter.setSizes([700, 250])
        
        layout.addWidget(splitter, stretch=1)

    # ═══════════════════════════════════════════════════════════════
    # BLOG MANAGEMENT
    # ═══════════════════════════════════════════════════════════════

    def _load_blog_list(self):
        """Populate the blog dropdown with the user's blogs."""
        self.blog_combo.clear()
        service = PublisherService(blog_name="")
        blogs = service.get_user_blogs()
        
        if not blogs:
            self.blog_combo.addItem("No blogs found — check API keys")
            return
            
        for blog in blogs:
            name = blog["name"]
            title = blog.get("title", name)
            label = f"{title} ({name})" if title != name else name
            if blog.get("primary"):
                label = f"★ {label}"
            self.blog_combo.addItem(label, name)

    # ═══════════════════════════════════════════════════════════════
    # POSTING
    # ═══════════════════════════════════════════════════════════════

    def _on_post_requested(self, payload: dict, media_files: dict):
        blog_name = self.blog_combo.currentData()
        if not blog_name:
            QMessageBox.warning(self, "No Blog", "Select a target blog first.")
            return

        self._set_posting_state(True)
        self.composer.post_btn.setText("⏳ Sending...")

        self.worker = PostWorker(blog_name, payload, media_files)
        self.worker.post_complete.connect(self._on_post_finished)
        self.worker.start()

    def _set_posting_state(self, posting: bool):
        self.composer.setEnabled(not posting)
        self.blog_combo.setEnabled(not posting)
        self.open_draft_btn.setEnabled(not posting and self.drafts_list.currentItem() is not None)
        self.save_draft_btn.setEnabled(not posting)
        self.new_draft_btn.setEnabled(not posting)
        self.delete_draft_btn.setEnabled(not posting and self.drafts_list.currentItem() is not None)
        self.drafts_list.setEnabled(not posting)

    def _on_post_finished(self, success: bool, error_msg: str):
        self._set_posting_state(False)
        self.composer.refresh_post_button_label()
        
        if success:
            QMessageBox.information(self, "Success", "Post sent to Tumblr successfully.")
            self.composer.clear_composer()
            self._loaded_draft_id = None
            self._draft_snapshot = None
            self.draft_status.setText("New post")
        else:
            QMessageBox.critical(self, "Post Failed", error_msg)
        self.composer.refresh_post_button_label()

    # ═══════════════════════════════════════════════════════════════
    # DRAFTS
    # ═══════════════════════════════════════════════════════════════

    def _load_drafts(self):
        self.drafts_list.clear()
        blog_name = self.blog_combo.currentData()
        drafts = self.db.list_drafts(blog_name=blog_name) if blog_name else self.db.list_drafts()
        for draft in drafts:
            title = draft.get("title") or "Untitled Draft"
            item = QListWidgetItem(title)
            item.setData(Qt.ItemDataRole.UserRole, draft["id"])
            item.setToolTip(f"{draft.get('blog_name', '')} · Updated {draft.get('updated_at', '')}")
            self.drafts_list.addItem(item)
        self.draft_count.setText(f"{len(drafts)} draft" + ("s" if len(drafts) != 1 else ""))
        self.drafts_stack.setCurrentWidget(self.drafts_list if drafts else self.drafts_empty)

    def _on_draft_selection_changed(self, current, _previous):
        selected = current is not None
        self.open_draft_btn.setEnabled(selected)
        self.delete_draft_btn.setEnabled(selected)

    def _on_draft_double_clicked(self, item: QListWidgetItem):
        self._open_draft(item)

    def _open_selected_draft(self):
        item = self.drafts_list.currentItem()
        if item:
            self._open_draft(item)

    def _composer_has_unsaved_changes(self) -> bool:
        current = self.composer.draft_data()
        if self._loaded_draft_id is not None:
            return self._draft_snapshot is not None and current != self._draft_snapshot
        return bool(current["title"].strip() or current["tags"].strip() or current["body_blocks"])

    def _confirm_leave_composer(self) -> bool:
        if not self._composer_has_unsaved_changes():
            return True
        box = QMessageBox(self)
        box.setWindowTitle("Unsaved post changes")
        box.setText("Save changes to the current post before continuing?")
        save_button = box.addButton("Save Draft", QMessageBox.ButtonRole.AcceptRole)
        discard_button = box.addButton("Discard Changes", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is save_button:
            self._save_draft()
            return not self._composer_has_unsaved_changes()
        return box.clickedButton() is discard_button

    def _open_draft(self, item: QListWidgetItem):
        draft_id = item.data(Qt.ItemDataRole.UserRole)
        if not self._confirm_leave_composer():
            return
        draft = self.db.get_draft(draft_id)
        if not draft:
            QMessageBox.warning(self, "Draft unavailable", "This draft could not be found.")
            self._load_drafts()
            return
        blog_index = self.blog_combo.findData(draft.get("blog_name"))
        if blog_index >= 0:
            self.blog_combo.setCurrentIndex(blog_index)
        missing = self.composer.load_draft(draft)
        self._loaded_draft_id = draft_id
        self._draft_snapshot = self.composer.draft_data()
        self.draft_status.setText(f"Editing: {draft.get('title') or 'Untitled Draft'}")
        if missing:
            QMessageBox.warning(
                self,
                "Some draft images are unavailable",
                "The draft was opened, but these image files could not be found:\n\n" + "\n".join(missing),
            )

    def _save_draft(self):
        blog_name = self.blog_combo.currentData()
        if not blog_name:
            QMessageBox.warning(self, "No Blog", "Select a target blog before saving this draft.")
            return
        data = self.composer.draft_data()
        if not data["body_blocks"] and not data["title"].strip():
            QMessageBox.information(self, "Empty Draft", "Add a title or a Text/Image block before saving.")
            return
        if self._loaded_draft_id is None:
            self._loaded_draft_id = self.db.create_draft(blog_name=blog_name, **data)
        else:
            self.db.update_draft(self._loaded_draft_id, blog_name=blog_name, **data)
        self._draft_snapshot = self.composer.draft_data()
        self.draft_status.setText(f"Saved: {data['title'].strip() or 'Untitled Draft'}")
        self._load_drafts()
        for index in range(self.drafts_list.count()):
            item = self.drafts_list.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == self._loaded_draft_id:
                self.drafts_list.setCurrentItem(item)
                break

    def _new_post(self):
        if not self._confirm_leave_composer():
            return
        self._loaded_draft_id = None
        self._draft_snapshot = None
        self.composer.clear_composer()
        self.draft_status.setText("New post")
        self.composer.refresh_post_button_label()

    def _on_delete_draft(self):
        item = self.drafts_list.currentItem()
        if not item:
            return
        draft_id = item.data(Qt.ItemDataRole.UserRole)
        self.db.delete_draft(draft_id)
        self._load_drafts()