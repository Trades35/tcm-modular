"""
Reblog Web UI — visual reblog tree with clickable nodes.
With Refresh Notes feature, manual input, and Gallery selection support.
"""

import os
import math
import subprocess
import tempfile
import hashlib
from pathlib import Path
from datetime import datetime

import requests

from PySide6.QtCore import Qt, QThread, Signal, QRectF, QPointF
from PySide6.QtGui import QPen, QBrush, QColor, QFont, QPainter, QPixmap, QPainterPath
from PySide6.QtWidgets import (
    QVBoxLayout,
    QHBoxLayout,
    QWidget,
    QLabel,
    QPushButton,
    QMessageBox,
    QGroupBox,
    QSplitter,
    QScrollArea,
    QFrame,
    QLineEdit,
    QGraphicsView,
    QGraphicsScene,
    QGraphicsEllipseItem,
    QGraphicsLineItem,
    QGraphicsTextItem,
    QGraphicsItem,
)

from ...service import ArchiverService

# Node ring colors — kept meaningful even with avatars filling the node,
# same way Discord/Slack use a colored ring around a profile picture
# rather than replacing it.
COLOR_ORIGINAL = QColor("#f9c74f")     # gold — the post being viewed
COLOR_ADDED = QColor("#a6e3a1")        # green — reblog with added content
COLOR_PLAIN = QColor("#6c7bd9")        # blue — reblog, nothing added
COLOR_SELECTED_RING = QColor("#00e5ff")  # cyan — selection highlight
COLOR_HOVER_RING = QColor("#f5f5f5")   # near-white — hover highlight
COLOR_EDGE = QColor("#45475a")
COLOR_EDGE_SELECTED = QColor("#00e5ff")

# On-disk avatar cache — self-contained inside this submodule (not core,
# not shared with anything else), keyed by blog name so repeat visits to
# the same reblog trees don't re-download avatars every time.
AVATAR_CACHE_DIR = Path(tempfile.gettempdir()) / "tcm_avatar_cache"


class ReblogWebWidget(QWidget):
    """Reblog web visualization tab."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._archiver = None
        self._current_post_id = None
        self._reblog_data = None
        self._worker = None
        self._node_items = {}
        self._edge_items = {}
        self._selected_node_id = None
        # blog_name -> QPixmap, shared for the widget's lifetime so
        # switching posts (or re-fetching the same one) doesn't
        # re-download avatars for blogs we've already seen this session.
        self._avatar_cache = {}
        self._avatar_worker = None
        self._preview_post_url = None
        self._preview_worker = None
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # ── Controls ──────────────────────────────────────────────
        controls = QHBoxLayout()

        self.status_label = QLabel("Select a post from the Gallery or enter a Post ID")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        controls.addWidget(self.status_label, stretch=1)

        # ── Manual post ID input ──────────────────────────────────
        controls.addWidget(QLabel("Post ID:"))
        self.post_id_input = QLineEdit()
        self.post_id_input.setPlaceholderText("Enter post ID...")
        self.post_id_input.setMaximumWidth(150)
        controls.addWidget(self.post_id_input)

        self.fetch_btn = QPushButton("📊 Fetch Reblogs")
        self.fetch_btn.setObjectName("primaryButton")
        self.fetch_btn.clicked.connect(self._fetch_reblogs)
        controls.addWidget(self.fetch_btn)

        self.refresh_notes_btn = QPushButton("🔄 Refresh Notes")
        self.refresh_notes_btn.clicked.connect(self._refresh_notes)
        controls.addWidget(self.refresh_notes_btn)

        self.post_id_label = QLabel("")
        self.post_id_label.setStyleSheet("color: #cba6f7; font-size: 11px; font-weight: 600;")
        controls.addWidget(self.post_id_label)

        self.refresh_btn = QPushButton("🔄 Refresh")
        self.refresh_btn.clicked.connect(self.refresh)
        controls.addWidget(self.refresh_btn)

        layout.addLayout(controls)

        # ── Reblog Web Display ────────────────────────────────────
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: Graph canvas
        tree_container = QWidget()
        tree_layout = QVBoxLayout(tree_container)
        tree_layout.setContentsMargins(0, 0, 0, 0)

        self.graph_scene = QGraphicsScene(self)
        self.graph_view = ReblogGraphView(self.graph_scene, host_widget=self)
        self.graph_view.setStyleSheet("""
            QGraphicsView {
                border: 1px solid #313244;
                border-radius: 6px;
                background-color: #11111b;
            }
        """)

        self.placeholder_label = QLabel("🔗 Select a post and click 'Fetch Reblogs'")
        self.placeholder_label.setStyleSheet("""
            QLabel {
                color: #6c7086;
                font-size: 14px;
                padding: 40px;
            }
        """)
        self.placeholder_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        tree_layout.addWidget(self.placeholder_label)
        tree_layout.addWidget(self.graph_view)
        self.graph_view.hide()

        splitter.addWidget(tree_container)

        # Right: Details panel — wrapped in a scroll area. On a shorter
        # window, this sidebar's content (Selected Reblogger + Stats +
        # Legend + Post Preview) can exceed the visible height; without
        # this, the bottom of it just gets clipped with no way to reach
        # it, which is exactly what happened in windowed mode.
        details_scroll = QScrollArea()
        details_scroll.setWidgetResizable(True)
        details_scroll.setMaximumWidth(300)
        details_scroll.setFrameShape(QFrame.Shape.NoFrame)
        details_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        details_container = QWidget()
        details_layout = QVBoxLayout(details_container)
        details_layout.setContentsMargins(8, 0, 8, 8)
        details_layout.setSpacing(8)

        # Selected node info
        info_group = QGroupBox("Selected Reblogger")
        info_layout = QVBoxLayout(info_group)

        self.info_blog_label = QLabel("No selection")
        self.info_blog_label.setStyleSheet("color: #cdd6f4; font-size: 13px; font-weight: 600;")
        info_layout.addWidget(self.info_blog_label)

        self.info_timestamp_label = QLabel("")
        self.info_timestamp_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        info_layout.addWidget(self.info_timestamp_label)

        self.info_content_label = QLabel("")
        self.info_content_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        self.info_content_label.setWordWrap(True)
        info_layout.addWidget(self.info_content_label)

        self.info_added_label = QLabel("")
        self.info_added_label.setStyleSheet("color: #a6e3a1; font-size: 11px;")
        info_layout.addWidget(self.info_added_label)

        self.open_url_btn = QPushButton("🔗 Open on Tumblr")
        self.open_url_btn.setEnabled(False)
        self.open_url_btn.clicked.connect(self._open_selected_url)
        info_layout.addWidget(self.open_url_btn)

        details_layout.addWidget(info_group)

        # Stats
        stats_group = QGroupBox("Reblog Stats")
        stats_layout = QVBoxLayout(stats_group)

        self.stats_total_label = QLabel("Total reblogs: 0")
        self.stats_total_label.setStyleSheet("color: #cdd6f4; font-size: 12px;")
        stats_layout.addWidget(self.stats_total_label)

        self.stats_chain_label = QLabel("Chain depth: 0")
        self.stats_chain_label.setStyleSheet("color: #cdd6f4; font-size: 12px;")
        stats_layout.addWidget(self.stats_chain_label)

        self.stats_notes_label = QLabel("Notes: 0")
        self.stats_notes_label.setStyleSheet("color: #f9e2af; font-size: 12px;")
        stats_layout.addWidget(self.stats_notes_label)

        details_layout.addWidget(stats_group)

        # Legend
        legend_group = QGroupBox("Legend")
        legend_layout = QVBoxLayout(legend_group)

        legend_items = [
            ("🟡", "Original post"),
            ("🟢", "Added content"),
            ("🔵", "Reblog (no added)"),
            ("🩵", "Selected"),
        ]

        for color, label in legend_items:
            item = QLabel(f"{color} {label}")
            item.setStyleSheet("color: #a6adc8; font-size: 11px;")
            legend_layout.addWidget(item)

        hint = QLabel("Scroll to zoom · hover a node for details · click to select, empty space to deselect · double-click to open on Tumblr")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #6c7086; font-size: 10px; margin-top: 4px;")
        legend_layout.addWidget(hint)

        details_layout.addWidget(legend_group)

        # Post Preview — small thumbnail of the root post itself, similar
        # to Tumblr's own reblog-graph view. Fixed small size per request
        # (this isn't meant to replace Gallery/Text for actually viewing
        # content, just a quick "which post am I looking at" reminder).
        preview_group = QGroupBox("Post Preview")
        preview_layout = QVBoxLayout(preview_group)

        self.preview_label = QLabel("No preview yet")
        self.preview_label.setFixedSize(200, 200)
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setWordWrap(True)
        self.preview_label.setStyleSheet(
            "background-color: #181825; border: 1px solid #313244; "
            "border-radius: 6px; color: #6c7086; font-size: 11px; padding: 8px;"
        )
        self.preview_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_label.mousePressEvent = lambda event: self._open_url_in_browser(self._preview_post_url)
        preview_layout.addWidget(self.preview_label, alignment=Qt.AlignmentFlag.AlignHCenter)

        preview_hint = QLabel("Click to open on Tumblr")
        preview_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_hint.setStyleSheet("color: #6c7086; font-size: 10px;")
        preview_layout.addWidget(preview_hint)

        details_layout.addWidget(preview_group)

        details_layout.addStretch()
        details_scroll.setWidget(details_container)
        splitter.addWidget(details_scroll)

        splitter.setSizes([500, 300])
        layout.addWidget(splitter)

    def set_archiver(self, archiver):
        self._archiver = archiver

    def on_profile_changed(self, name: str):
        """Called when blog profile changes."""
        self.refresh()

    def refresh(self):
        """Refresh the reblog web display."""
        self._current_post_id = None
        self._reblog_data = None
        self.post_id_label.setText("")
        self.post_id_input.clear()
        self._show_placeholder("Select a post from the Gallery or enter a Post ID")
        self._clear_details()

    def load_post(self, post_id: str):
        """
        Select a post by ID (called from Gallery selection). This only
        pre-fills the Post ID field and updates the label — it does NOT
        fetch automatically. Fetching is a deliberate action via the
        'Fetch Reblogs' button, so browsing the Gallery never silently
        burns Tumblr API calls in the background.
        """
        if not post_id:
            return

        self._current_post_id = post_id
        self.post_id_label.setText(f"Post: {post_id}")
        self.post_id_input.setText(post_id)
        self._show_placeholder(f"Post {post_id} selected — click 'Fetch Reblogs' to load its reblog web.")
        self.status_label.setText(f"📌 Selected post {post_id} from Gallery — ready to fetch")

    def _show_placeholder(self, message: str):
        """Show placeholder message, hiding the graph canvas."""
        if self._avatar_worker is not None and self._avatar_worker.isRunning():
            self._avatar_worker.requestInterruption()
        if self._preview_worker is not None and self._preview_worker.isRunning():
            self._preview_worker.requestInterruption()
        self._preview_post_url = None
        self.preview_label.setPixmap(QPixmap())
        self.preview_label.setText("No preview yet")
        self.graph_scene.clear()
        self._node_items = {}
        self._edge_items = {}
        self._selected_node_id = None
        self.graph_view.hide()
        self.placeholder_label.setText(message)
        self.placeholder_label.show()

    def _clear_details(self):
        """Clear the details panel."""
        self.info_blog_label.setText("No selection")
        self.info_timestamp_label.setText("")
        self.info_content_label.setText("")
        self.info_added_label.setText("")
        self.open_url_btn.setEnabled(False)
        self.stats_total_label.setText("Total reblogs: 0")
        self.stats_chain_label.setText("Chain depth: 0")
        self.stats_notes_label.setText("Notes: 0")

    def _do_fetch(self, post_id: str):
        """Internal method to fetch reblog data."""
        if not self._archiver:
            QMessageBox.warning(self, "No Archiver", "Archiver not set.")
            return

        output_dir = self._archiver.get_output_dir()
        if not output_dir:
            QMessageBox.warning(self, "No Output", "Select a blog profile first.")
            return

        self.fetch_btn.setEnabled(False)
        self.refresh_notes_btn.setEnabled(False)
        self.status_label.setText(f"Fetching reblogs for post {post_id}...")

        self._worker = FetchReblogsWorker(
            blog_name=self._archiver.get_current_blog(),
            output_dir=output_dir,
            post_id=post_id,
        )
        self._worker.reblog_data_ready.connect(self._on_reblog_data)
        self._worker.error_occurred.connect(self._on_fetch_error)
        self._worker.start()

    def _fetch_reblogs(self):
        """Fetch reblog data for a user-entered post ID."""
        post_id = self.post_id_input.text().strip()
        
        if not post_id:
            QMessageBox.information(
                self,
                "Missing Post ID",
                "Please enter a post ID in the field above.\n\n"
                "You can find post IDs in the Gallery tab."
            )
            return

        self._current_post_id = post_id
        self.post_id_label.setText(f"Post: {post_id}")
        self._do_fetch(post_id)

    def _refresh_notes(self):
        """Refresh notes for the currently selected post."""
        if not self._current_post_id:
            QMessageBox.information(self, "No Post", "Fetch a post first.")
            return

        if not self._archiver:
            QMessageBox.warning(self, "No Archiver", "Archiver not set.")
            return

        output_dir = self._archiver.get_output_dir()
        if not output_dir:
            QMessageBox.warning(self, "No Output", "Select a blog profile first.")
            return

        self.status_label.setText(f"🔄 Refreshing notes for post {self._current_post_id}...")
        self.fetch_btn.setEnabled(False)
        self.refresh_notes_btn.setEnabled(False)

        self._worker = FetchReblogsWorker(
            blog_name=self._archiver.get_current_blog(),
            output_dir=output_dir,
            post_id=self._current_post_id,
        )
        self._worker.reblog_data_ready.connect(self._on_refresh_complete)
        self._worker.error_occurred.connect(self._on_fetch_error)
        self._worker.start()

    def _on_reblog_data(self, data: dict):
        """Handle reblog data from worker."""
        self.fetch_btn.setEnabled(True)
        self.refresh_notes_btn.setEnabled(True)
        self._reblog_data = data

        if not data or not data.get("reblog_chain"):
            self._show_placeholder("No reblog data found for this post.")
            self.status_label.setText("❌ No reblog data found")
            return

        self.status_label.setText(f"✅ Displaying reblog web for post {self._current_post_id}")
        self._render_reblog_tree(data["reblog_chain"])
        self._update_preview(data)

        self.stats_total_label.setText(f"Total reblogs: {data.get('total_reblogs', 0)}")
        self.stats_chain_label.setText(f"Chain depth: {data.get('chain_depth', 0)}")
        self.stats_notes_label.setText(f"Notes: {data.get('note_count', 0)}")

    def _on_refresh_complete(self, data: dict):
        """Handle refreshed data."""
        self.fetch_btn.setEnabled(True)
        self.refresh_notes_btn.setEnabled(True)

        old_count = self._reblog_data.get("note_count", 0) if self._reblog_data else 0
        new_count = data.get("note_count", 0)

        if new_count > old_count:
            self.status_label.setText(f"📈 Notes increased from {old_count} to {new_count}!")
            self._reblog_data = data
            self._render_reblog_tree(data["reblog_chain"])
            self._update_preview(data)
            self.stats_total_label.setText(f"Total reblogs: {data.get('total_reblogs', 0)}")
            self.stats_chain_label.setText(f"Chain depth: {data.get('chain_depth', 0)}")
            self.stats_notes_label.setText(f"Notes: {data.get('note_count', 0)}")
        elif new_count == old_count:
            self.status_label.setText(f"ℹ️ No changes — still {new_count} notes")
        else:
            self.status_label.setText(f"⚠️ Note count changed from {old_count} to {new_count}")
            self._reblog_data = data

    def _on_fetch_error(self, error: str):
        """Handle fetch error."""
        self.fetch_btn.setEnabled(True)
        self.refresh_notes_btn.setEnabled(True)
        self.status_label.setText("❌ Error fetching reblogs")
        self._show_placeholder(f"Error: {error}")
        QMessageBox.warning(self, "Error", f"Failed to fetch reblogs: {error}")

    def _render_reblog_tree(self, reblog_chain: list):
        """Render the reblog tree as a radial graph (nodes = blogs, edges = who-reblogged-from-whom)."""
        self.graph_scene.clear()
        self._node_items = {}
        self._edge_items = {}
        self._selected_node_id = None

        if not reblog_chain:
            self._show_placeholder("No reblog chain data available.")
            return

        self.placeholder_label.hide()
        self.graph_view.show()

        positions = _compute_radial_layout(reblog_chain)
        by_id = {n["id"]: n for n in reblog_chain}

        # Edges first, so nodes draw on top of the lines.
        for node in reblog_chain:
            parent_id = node.get("parent_id")
            if parent_id is None or parent_id not in positions:
                continue
            x1, y1 = positions[parent_id]
            x2, y2 = positions[node["id"]]
            edge = QGraphicsLineItem(x1, y1, x2, y2)
            edge.setPen(QPen(COLOR_EDGE, 1.5))
            edge.setZValue(0)
            self.graph_scene.addItem(edge)
            self._edge_items[node["id"]] = edge

        # Nodes on top.
        for node in reblog_chain:
            x, y = positions[node["id"]]
            is_root = node.get("parent_id") is None
            item = ReblogNodeItem(node, self, is_root=is_root)
            item.setPos(x, y)
            self.graph_scene.addItem(item)
            self._node_items[node["id"]] = item

        # Fit the whole graph in view, with a little breathing room.
        rect = self.graph_scene.itemsBoundingRect()
        margin = 40
        rect = rect.adjusted(-margin, -margin, margin, margin)
        self.graph_scene.setSceneRect(rect)
        self.graph_view.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        self.graph_view._zoom = 1.0

        self._load_avatars(reblog_chain)

    def _load_avatars(self, reblog_chain: list):
        """
        Apply any already-cached avatars immediately, then kick off a
        background fetch for the rest. Never blocks the UI — nodes just
        show their plain color fill until (if) an avatar arrives.
        """
        unique_blog_names = []
        seen = set()
        for node in reblog_chain:
            name = node.get("blog_name")
            if name and name not in seen:
                seen.add(name)
                unique_blog_names.append(name)

        to_fetch = []
        for name in unique_blog_names:
            cached = self._avatar_cache.get(name)
            if cached is not None:
                self._apply_avatar(name, cached)
            else:
                to_fetch.append(name)

        if not to_fetch:
            return

        # Cancel any in-flight fetch from a previous post before starting
        # a new one, so results don't cross-apply to the wrong tree.
        if self._avatar_worker is not None and self._avatar_worker.isRunning():
            self._avatar_worker.requestInterruption()
            self._avatar_worker.wait(500)

        self._avatar_worker = AvatarFetchWorker(to_fetch)
        self._avatar_worker.avatar_ready.connect(self._on_avatar_ready)
        self._avatar_worker.start()

    def _on_avatar_ready(self, blog_name: str, image_bytes: bytes):
        # QPixmap is constructed here, on the main/GUI thread — Qt doesn't
        # guarantee QPixmap is safe to build on a worker thread across all
        # platforms, so the worker only ever hands us raw bytes.
        pixmap = QPixmap()
        if not pixmap.loadFromData(image_bytes):
            return
        self._avatar_cache[blog_name] = pixmap
        self._apply_avatar(blog_name, pixmap)

    def _apply_avatar(self, blog_name: str, pixmap: QPixmap):
        """A blog can appear more than once in the tree (reblogged the
        same post twice) — apply the avatar to every matching node."""
        for item in self._node_items.values():
            if item.node_data.get("blog_name") == blog_name:
                item.set_avatar(pixmap)

    def _update_preview(self, data: dict):
        """Populate the small Post Preview panel — image, video poster,
        text snippet, or a plain 'no preview' placeholder, depending on
        what FetchReblogsWorker found in the post's content blocks."""
        self._preview_post_url = data.get("post_url", "")

        if self._preview_worker is not None and self._preview_worker.isRunning():
            self._preview_worker.requestInterruption()

        preview = data.get("preview") or {"type": "none"}
        ptype = preview.get("type")

        if ptype in ("image", "video") and preview.get("url"):
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText("Loading preview...")
            self._preview_worker = PreviewImageFetchWorker(preview["url"])
            self._preview_worker.image_ready.connect(self._on_preview_image_ready)
            self._preview_worker.start()
        elif ptype == "video":
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText("🎬 Video post\n(no thumbnail available)")
        elif ptype == "text":
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText(f"📝 {preview.get('text', 'Text post')}")
        else:
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText("No preview available")

    def _on_preview_image_ready(self, image_bytes: bytes):
        pixmap = QPixmap()
        if not pixmap.loadFromData(image_bytes):
            return
        scaled = pixmap.scaled(
            196, 196,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.preview_label.setText("")
        self.preview_label.setPixmap(scaled)

    def _clear_selection_highlight(self):
        """Un-highlight the currently selected node + its edge, if any.
        Shared by clicking a different node and clicking empty canvas."""
        if self._selected_node_id is None:
            return
        prev_item = self._node_items.get(self._selected_node_id)
        if prev_item:
            prev_item.set_selected_state(False)
        prev_edge = self._edge_items.get(self._selected_node_id)
        if prev_edge:
            prev_edge.setPen(QPen(COLOR_EDGE, 1.5))
        self._selected_node_id = None

    def _deselect_all(self):
        """Called when the user clicks empty canvas space — deselect
        without touching the Reblog Stats panel (those are whole-tree
        totals, not tied to a selection)."""
        self._clear_selection_highlight()
        self.info_blog_label.setText("No selection")
        self.info_timestamp_label.setText("")
        self.info_content_label.setText("")
        self.info_added_label.setText("")
        self.open_url_btn.setEnabled(False)

    def _on_node_clicked(self, node: dict, item: "ReblogNodeItem"):
        """Handle click on a graph node: select it, highlight its edge, show details."""
        self._clear_selection_highlight()

        self._selected_node_id = node["id"]
        item.set_selected_state(True)
        edge = self._edge_items.get(node["id"])
        if edge:
            edge.setPen(QPen(COLOR_EDGE_SELECTED, 2.5))

        blog_name = node.get("blog_name", "Unknown")
        timestamp = node.get("timestamp", "Unknown")
        has_added = node.get("has_added_content", False)
        post_url = node.get("post_url", "")

        self.info_blog_label.setText(f"📌 {blog_name}")
        self.info_timestamp_label.setText(f"📅 {timestamp}")
        self.info_content_label.setText("")
        self.info_added_label.setText("")

        if node.get("content"):
            content = node["content"][:200]
            if len(node["content"]) > 200:
                content += "..."
            self.info_content_label.setText(f"📝 {content}")

        if has_added:
            self.info_added_label.setText("✅ Added original content")

        self.open_url_btn.setEnabled(bool(post_url and "tumblr.com" in post_url))

    def _open_selected_url(self):
        """Open the currently-selected node's post on Tumblr (explicit action, not a click side effect)."""
        if self._selected_node_id is None:
            return
        node = None
        item = self._node_items.get(self._selected_node_id)
        if item:
            node = item.node_data
        if node:
            self._open_node_url(node)

    def _open_node_url(self, node: dict):
        """Open a node's post_url in the system browser."""
        self._open_url_in_browser(node.get("post_url", ""))

    @staticmethod
    def _open_url_in_browser(post_url: str):
        if not (post_url and "tumblr.com" in post_url):
            return
        try:
            import platform
            system = platform.system()
            if system == "Darwin":
                subprocess.Popen(["open", post_url])
            elif system == "Windows":
                os.startfile(post_url)
            else:
                subprocess.Popen(["xdg-open", post_url])
        except Exception:
            pass


class ReblogGraphView(QGraphicsView):
    """QGraphicsView with mouse-wheel zoom for the reblog web canvas."""

    def __init__(self, scene, host_widget=None, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self._zoom = 1.0
        self._host = host_widget

    def wheelEvent(self, event):
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        new_zoom = self._zoom * factor
        if 0.15 <= new_zoom <= 4.0:
            self.scale(factor, factor)
            self._zoom = new_zoom

    def mousePressEvent(self, event):
        # Clicking empty canvas (no node under the cursor) deselects,
        # matching the pan-to-navigate / click-to-select mental model.
        if self.itemAt(event.pos()) is None and self._host is not None:
            self._host._deselect_all()
        super().mousePressEvent(event)


class ReblogNodeItem(QGraphicsEllipseItem):
    """A single clickable blog node in the radial reblog web."""

    RADIUS = 12
    ROOT_RADIUS = 18

    def __init__(self, node_data: dict, host_widget, is_root: bool = False):
        radius = self.ROOT_RADIUS if is_root else self.RADIUS
        super().__init__(-radius, -radius, radius * 2, radius * 2)
        self.node_data = node_data
        self._host = host_widget
        self._is_root = is_root
        self._avatar_pixmap = None
        self._selected = False
        self._hovered = False

        if is_root:
            self._fill_color = COLOR_ORIGINAL
        elif node_data.get("has_added_content"):
            self._fill_color = COLOR_ADDED
        else:
            self._fill_color = COLOR_PLAIN

        self.setBrush(QBrush(self._fill_color))
        self.setZValue(2)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAcceptHoverEvents(True)
        self._update_tooltip()
        self._update_pen()

    def _update_tooltip(self):
        blog_name = self.node_data.get("blog_name", "Unknown")
        timestamp = self.node_data.get("timestamp", "")
        lines = [blog_name, timestamp]
        if self.node_data.get("has_added_content") and self.node_data.get("content"):
            snippet = self.node_data["content"][:80]
            if len(self.node_data["content"]) > 80:
                snippet += "..."
            lines.append(f'"{snippet}"')
        self.setToolTip("\n".join(l for l in lines if l))

    def _update_pen(self):
        """Selection takes priority over hover; both are distinct from
        the node's resting state (a thin dark outline)."""
        if self._selected:
            self.setPen(QPen(COLOR_SELECTED_RING, 3))
        elif self._hovered:
            self.setPen(QPen(COLOR_HOVER_RING, 2.5))
        else:
            self.setPen(QPen(QColor("#1e1e2e"), 2))

    def set_selected_state(self, selected: bool):
        self._selected = selected
        self._update_pen()

    def set_avatar(self, pixmap: QPixmap):
        self._avatar_pixmap = pixmap
        self.update()

    def hoverEnterEvent(self, event):
        self._hovered = True
        self._update_pen()
        self.setScale(1.15)
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event):
        self._hovered = False
        self._update_pen()
        self.setScale(1.0)
        super().hoverLeaveEvent(event)

    def paint(self, painter, option, widget=None):
        if self._avatar_pixmap is None:
            # No avatar loaded (yet, or fetch failed) — plain color fill,
            # identical to the original behavior.
            super().paint(painter, option, widget)
            return

        rect = self.rect()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip_path = QPainterPath()
        clip_path.addEllipse(rect)
        painter.setClipPath(clip_path)

        # Cover-fit: scale up to fill the circle, then center-crop —
        # avoids letterboxing on non-square avatars.
        scaled = self._avatar_pixmap.scaled(
            int(rect.width()),
            int(rect.height()),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        x = rect.x() + (rect.width() - scaled.width()) / 2
        y = rect.y() + (rect.height() - scaled.height()) / 2
        painter.drawPixmap(int(x), int(y), scaled)
        painter.restore()

        # Ring drawn on top, outline only — same pen as the color-fill
        # state, so the legend still means what it says.
        painter.setPen(self.pen())
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(rect)

    def mousePressEvent(self, event):
        self._host._on_node_clicked(self.node_data, self)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        self._host._open_node_url(self.node_data)
        super().mouseDoubleClickEvent(event)


class PreviewImageFetchWorker(QThread):
    """
    Fetches a single image in the background — the root post's own
    image, or a video block's poster thumbnail, for the small Post
    Preview panel. Same GUI-thread-only QPixmap rule as AvatarFetchWorker:
    this only ever hands back raw bytes.
    """

    image_ready = Signal(bytes)

    def __init__(self, url: str):
        super().__init__()
        self.url = url

    def run(self):
        try:
            resp = requests.get(self.url, timeout=10)
            if resp.status_code == 200 and resp.content:
                self.image_ready.emit(resp.content)
        except Exception:
            pass


class AvatarFetchWorker(QThread):
    """
    Fetches blog avatars in the background. Tumblr's avatar endpoint is
    public — unsigned requests get the image directly, no OAuth needed —
    so this uses plain `requests`, not the authenticated tumblr_client.

    Disk-cached (self-contained to this submodule, not core) so repeat
    visits don't re-download the same avatars every session. Checks
    isInterruptionRequested() between blogs so switching to a different
    post's tree cleanly abandons an in-progress fetch instead of racing it.
    """

    avatar_ready = Signal(str, bytes)  # blog_name, raw image bytes

    AVATAR_SIZE = 64
    REQUEST_TIMEOUT = 8

    def __init__(self, blog_names: list):
        super().__init__()
        self.blog_names = blog_names

    def run(self):
        try:
            AVATAR_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass  # Cache dir couldn't be created — just skip disk caching, still fetch live.

        for blog_name in self.blog_names:
            if self.isInterruptionRequested():
                return

            safe_name = "".join(c for c in blog_name if c.isalnum() or c in ("-", "_")) or "unknown"
            cache_file = AVATAR_CACHE_DIR / f"{safe_name}.img"

            if cache_file.exists():
                try:
                    data = cache_file.read_bytes()
                    if data:
                        self.avatar_ready.emit(blog_name, data)
                        continue
                except Exception:
                    pass  # Fall through to a live fetch if the cache read fails.

            try:
                url = f"https://api.tumblr.com/v2/blog/{blog_name}.tumblr.com/avatar/{self.AVATAR_SIZE}"
                resp = requests.get(url, timeout=self.REQUEST_TIMEOUT, allow_redirects=True)
                if resp.status_code == 200 and resp.content:
                    data = resp.content
                    self.avatar_ready.emit(blog_name, data)
                    try:
                        cache_file.write_bytes(data)
                    except Exception:
                        pass  # Non-fatal — just means no disk cache for next time.
            except Exception:
                continue  # One blog's avatar failing shouldn't stop the rest.


def _compute_radial_layout(nodes: list) -> dict:
    """
    Radial tidy-tree layout: the root sits at the center, each node's
    angular span is proportional to how many descendants it has, and
    depth increases outward ring by ring. This is what gives the
    "dandelion" look — a node with many reblogs-of-its-reblog becomes a
    wide hub further out, while single-reblog branches stay tight.
    Returns {node_id: (x, y)}.
    """
    by_id = {n["id"]: n for n in nodes}
    children: dict = {n["id"]: [] for n in nodes}
    root_id = None
    for n in nodes:
        if n.get("parent_id") is None:
            root_id = n["id"]
        else:
            children.setdefault(n["parent_id"], []).append(n["id"])

    if root_id is None:
        # Defensive fallback — shouldn't happen, but never crash a render.
        root_id = nodes[0]["id"]

    subtree_size: dict = {}

    def _count(node_id):
        kids = children.get(node_id, [])
        if not kids:
            subtree_size[node_id] = 1
            return 1
        total = sum(_count(k) for k in kids)
        subtree_size[node_id] = total
        return total

    _count(root_id)

    positions = {root_id: (0.0, 0.0)}
    ring_spacing = 90

    def _place(node_id, angle_start, angle_end, depth):
        kids = children.get(node_id, [])
        if not kids:
            return
        span = angle_end - angle_start
        total_weight = subtree_size[node_id] or 1
        cursor = angle_start
        for k in kids:
            weight = subtree_size[k]
            k_span = span * (weight / total_weight)
            k_angle = cursor + k_span / 2
            radius = ring_spacing * depth
            x = radius * math.cos(k_angle)
            y = radius * math.sin(k_angle)
            positions[k] = (x, y)
            _place(k, cursor, cursor + k_span, depth + 1)
            cursor += k_span

    _place(root_id, 0.0, 2 * math.pi, 1)
    return positions


class FetchReblogsWorker(QThread):
    """Worker thread for fetching reblog data."""

    reblog_data_ready = Signal(dict)
    error_occurred = Signal(str)

    def __init__(self, blog_name: str, output_dir: str, post_id: str):
        super().__init__()
        self.blog_name = blog_name
        self.output_dir = output_dir
        self.post_id = post_id

    def run(self):
        service = None
        try:
            service = ArchiverService(blog_name=self.blog_name, output_dir=self.output_dir)

            if not service.is_ready:
                self.error_occurred.emit("Tumblr API keys not configured.")
                return

            response = service.tumblr_client.posts(
                self.blog_name,
                id=self.post_id,
                npf=True,
                limit=20,
            )
            posts = response.get("posts", [])

            if not posts:
                self.error_occurred.emit(f"Post {self.post_id} not found.")
                return

            post = posts[0]

            # trail = Tumblr's own ancestor lineage for this specific post
            # (who this post was reblogged FROM, going upward). We don't
            # currently render that upward chain — the tree below is built
            # from notes, which covers who reblogged FROM this post
            # (downward) instead, matching what "Reblog Web" is meant to
            # show. Kept here for the debug line below.
            trail = post.get("trail", [])

            # ── Fetch ALL notes via the dedicated, paginated notes
            # endpoint. The notes_info=True flag on posts() only ever
            # returns the first ~50 notes with no way to page further —
            # that's why posts with a lot of notes were silently
            # truncated. client.notes() supports proper before_timestamp
            # cursor pagination.
            all_notes = []
            before_timestamp = None
            max_pages = 40  # safety cap (~2000 notes) against a runaway loop
            for _ in range(max_pages):
                kwargs = {"id": self.post_id, "mode": "all"}
                if before_timestamp:
                    kwargs["before_timestamp"] = before_timestamp
                notes_resp = service.tumblr_client.notes(self.blog_name, **kwargs)
                page_notes = notes_resp.get("notes", [])
                if not page_notes:
                    break
                all_notes.extend(page_notes)
                next_link = notes_resp.get("_links", {}).get("next")
                if not next_link:
                    break
                before_timestamp = next_link.get("query_params", {}).get("before_timestamp")
                if not before_timestamp:
                    break

            # ── Parse notes into a real tree ───────────────────────
            # Tumblr's reblog notes include reblog_parent_blog_name — the
            # blog THIS reblog came from. That's what lets us build an
            # actual parent→child tree (who reblogged from whom) instead
            # of a flat chronological list. We process notes oldest-first
            # so that by the time we see "Y reblogged from X", X's own
            # node already exists to attach Y to.
            reblog_notes = [n for n in all_notes if n.get("type") == "reblog"]
            reblog_notes_sorted = sorted(reblog_notes, key=lambda n: n.get("timestamp") or 0)

            original_blog_name = post.get("blog_name", "Unknown")
            root_id = 0
            nodes = [{
                "id": root_id,
                "parent_id": None,
                "blog_name": original_blog_name,
                "timestamp": post.get("date", ""),
                "post_url": post.get("post_url", ""),
                "has_added_content": True,
                "is_reblog": False,
                "content": post.get("caption", "") or post.get("body", ""),
            }]

            # Tracks each blog's most recent reblog node — so if someone
            # later reblogs "from" that blog, we know exactly which node
            # to attach them under. Seeded with the original poster.
            latest_node_for_blog = {original_blog_name: root_id}
            seen_dedup_keys = set()
            next_id = 1

            for note in reblog_notes_sorted:
                # Notes are FLAT objects — blog_name/blog_url live
                # directly on the note. There is no nested "blog" object
                # here (that nested shape only exists on trail items,
                # which have a different schema entirely). Reading
                # note.get("blog", {}) always returned {}, which is why
                # every reblogger's name was silently collapsing to
                # "Unknown".
                blog_name = note.get("blog_name") or "Unknown"

                ts = note.get("timestamp")
                if ts and isinstance(ts, int):
                    ts_str = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
                else:
                    ts_str = str(ts) if ts else ""

                dedup_key = (blog_name, ts_str)
                if dedup_key in seen_dedup_keys:
                    continue
                seen_dedup_keys.add(dedup_key)

                parent_blog_name = note.get("reblog_parent_blog_name")
                parent_id = latest_node_for_blog.get(parent_blog_name, root_id)

                node_id = next_id
                next_id += 1

                nodes.append({
                    "id": node_id,
                    "parent_id": parent_id,
                    "blog_name": blog_name,
                    "timestamp": ts_str,
                    "post_url": note.get("blog_url", ""),
                    "has_added_content": bool(note.get("added_text")),
                    "is_reblog": True,
                    "content": note.get("added_text", ""),
                })

                # Later reblogs "from" this blog should attach here.
                latest_node_for_blog[blog_name] = node_id

            # ── Tree depth (walk parent pointers, not just node count —
            # a wide tree with many direct children of root is only
            # depth 2, even with 26 total nodes) ────────────────────
            by_id = {n["id"]: n for n in nodes}

            def _depth_of(node_id):
                d = 1
                while by_id[node_id]["parent_id"] is not None:
                    node_id = by_id[node_id]["parent_id"]
                    d += 1
                return d

            max_depth = max((_depth_of(n["id"]) for n in nodes), default=1)

            # ── Debug ──────────────────────────────────────────────
            print(f"\n📊 Reblog tree for post {self.post_id}")
            print(f"  Total nodes: {len(nodes)}")
            print(f"  Trail items: {len(trail)}")
            print(f"  Notes fetched (all pages): {len(all_notes)} / {post.get('note_count', '?')} reported")
            print(f"  Reblog notes: {len(reblog_notes)}")
            print(f"  Max chain depth: {max_depth}")
            for n in nodes:
                parent_name = by_id[n["parent_id"]]["blog_name"] if n["parent_id"] is not None else "—"
                print(f"  #{n['id']} {n.get('blog_name')} (from: {parent_name}, {n.get('timestamp')})")

            data = {
                "post_id": self.post_id,
                "note_count": post.get("note_count", 0),
                "total_reblogs": len(nodes) - 1 if nodes else 0,
                "chain_depth": max_depth,
                "reblog_chain": nodes,
                "post_url": post.get("post_url", ""),
                "preview": self._extract_preview(post),
            }

            self.reblog_data_ready.emit(data)

        except Exception as e:
            import traceback
            traceback.print_exc()
            self.error_occurred.emit(str(e))
        finally:
            if service is not None:
                service.close()

    @staticmethod
    def _extract_preview(post: dict) -> dict:
        """
        Pull a small preview out of the post's NPF content blocks: the
        first image, or a video's poster thumbnail if it has one, or
        (for text-only posts) a short text snippet. Returns a dict with
        a "type" of "image" / "video" / "text" / "none" so the UI knows
        what kind of placeholder to show if there's nothing to fetch.
        """
        for block in post.get("content", []):
            b_type = block.get("type")

            if b_type == "image":
                media = block.get("media", [])
                if isinstance(media, dict):
                    media = [media]
                if media:
                    # NPF lists image media largest-first — but don't
                    # assume it, pick the largest by width explicitly.
                    best = max(media, key=lambda m: m.get("width", 0))
                    if best.get("url"):
                        return {"type": "image", "url": best["url"]}

            elif b_type == "video":
                poster = block.get("poster", [])
                if isinstance(poster, dict):
                    poster = [poster]
                if poster:
                    best = max(poster, key=lambda m: m.get("width", 0))
                    if best.get("url"):
                        return {"type": "video", "url": best["url"]}
                return {"type": "video", "url": None}  # video with no poster image available

        # No image/video block found — fall back to a text snippet.
        text_parts = [b.get("text", "") for b in post.get("content", []) if b.get("type") == "text"]
        snippet = " ".join(text_parts).strip()
        if snippet:
            return {"type": "text", "text": snippet[:140] + ("..." if len(snippet) > 140 else "")}

        return {"type": "none"}