"""
Reblog Web UI — visual reblog tree with clickable nodes.

The graph is rendered with QGraphicsScene: each node is a colored dot
(original = gold, added content = green, plain reblog = blue), edges
show who reblogged from whom. Two layout modes:

    Tree  — radial tidy-tree: root at center, depth increases outward.
            Good for understanding reblog chains.
    Graph — branch-aware radial layout with extra space between generations.
            Nodes drift gently around their positions and can be repositioned.

Notes are fetched page-by-page and cached in a local SQLite DB, so a
download can be paused and resumed across runs. Avatars are fetched
lazily (only for the currently selected node) and disk-cached.

Data lives in the app data dir, not temp — see _notes_db_path() below.
"""

import math
import os
import platform
import re
import random
import subprocess
import time
from datetime import datetime
from pathlib import Path

import requests
from PySide6.QtCore import QPointF, QThread, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsPolygonItem,
    QGraphicsRectItem,
    QGraphicsSimpleTextItem,
    QGraphicsScene,
    QGraphicsView,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.config import get_config
from core.paths import app_data_dir
from .database import NotesDatabase

# Colors
COLOR_ORIGINAL = QColor("#f9c74f")       # gold — the post being viewed
COLOR_ADDED = QColor("#a6e3a1")          # green — reblog with added content
COLOR_PLAIN = QColor("#6c7bd9")          # blue — plain reblog
COLOR_SELECTED_RING = QColor("#00e5ff")  # cyan — selection highlight
COLOR_HOVER_RING = QColor("#f5f5f5")     # near-white — hover highlight
COLOR_EDGE = QColor("#45475a")
COLOR_EDGE_SELECTED = QColor("#00e5ff")
COLOR_EDGE_ARROW = QColor("#7f849c")
COLOR_PATH = QColor("#89dceb")

MAX_GRAPH_LAYOUT_NODES = 800


def _notes_db_path() -> Path:
    """Persistent notes cache path (survives reboots)."""
    return app_data_dir() / "notes_cache" / "notes.db"


def _avatar_cache_dir() -> Path:
    """Persistent avatar cache path."""
    return app_data_dir() / "avatar_cache"


def _make_circular_pixmap(source: QPixmap, size: int) -> QPixmap:
    """Scale + center-crop + circular-mask a pixmap."""
    scaled = source.scaled(
        size, size,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x = max(0, (scaled.width() - size) // 2)
    y = max(0, (scaled.height() - size) // 2)
    cropped = scaled.copy(x, y, size, size)

    result = QPixmap(size, size)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addEllipse(0, 0, size, size)
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, cropped)
    painter.end()
    return result


# ═══════════════════════════════════════════════════════════════════
# Data builders (pure — testable without Qt)
# ═══════════════════════════════════════════════════════════════════


def build_reblog_tree(post: dict, reblog_notes: list) -> tuple[list[dict], int]:
    """
    Build a parent->child reblog tree from a post and its reblog notes.
    Returns (nodes, max_depth).
    """
    notes = sorted(reblog_notes, key=lambda n: n.get("timestamp") or 0)
    original = post.get("blog_name", "Unknown")

    nodes = [{
        "id": 0,
        "parent_id": None,
        "blog_name": original,
        "timestamp": post.get("date", ""),
        "post_url": post.get("post_url", ""),
        "has_added_content": True,
        "content": post.get("caption", "") or post.get("body", ""),
    }]

    latest_for_blog = {original: 0}
    seen = set()
    next_id = 1

    for note in notes:
        blog = note.get("blog_name") or "Unknown"
        ts = note.get("timestamp")
        ts_str = (
            datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
            if isinstance(ts, int) else (str(ts) if ts else "")
        )

        key = (blog, ts_str)
        if key in seen:
            continue
        seen.add(key)

        parent_blog = note.get("reblog_parent_blog_name")
        parent_id = latest_for_blog.get(parent_blog, 0)

        nodes.append({
            "id": next_id,
            "parent_id": parent_id,
            "blog_name": blog,
            "timestamp": ts_str,
            "post_url": note.get("blog_url", ""),
            "has_added_content": bool(note.get("added_text")),
            "content": note.get("added_text", ""),
        })
        latest_for_blog[blog] = next_id
        next_id += 1

    by_id = {n["id"]: n for n in nodes}

    def _depth(node_id):
        d = 1
        while by_id[node_id]["parent_id"] is not None:
            node_id = by_id[node_id]["parent_id"]
            d += 1
        return d

    max_depth = max((_depth(n["id"]) for n in nodes), default=1)
    return nodes, max_depth


def extract_preview(post: dict) -> dict:
    """Pick a small preview for the post: image, video poster, or text."""
    for block in post.get("content", []):
        t = block.get("type")
        if t == "image":
            media = block.get("media", [])
            if isinstance(media, dict):
                media = [media]
            if media:
                best = max(media, key=lambda m: m.get("width", 0))
                if best.get("url"):
                    return {"type": "image", "url": best["url"]}
        elif t == "video":
            poster = block.get("poster", [])
            if isinstance(poster, dict):
                poster = [poster]
            if poster:
                best = max(poster, key=lambda m: m.get("width", 0))
                if best.get("url"):
                    return {"type": "video", "url": best["url"]}
            return {"type": "video", "url": None}

    text = " ".join(
        b.get("text", "") for b in post.get("content", []) if b.get("type") == "text"
    ).strip()
    if text:
        return {"type": "text", "text": text[:140] + ("..." if len(text) > 140 else "")}
    return {"type": "none"}


def _compute_radial_layout(
    nodes: list[dict], ring: float = 90, rotation: float = 0.0
) -> dict[int, tuple[float, float]]:
    """Radial tidy-tree: root at center, depth increases outward."""
    children: dict[int, list[int]] = {n["id"]: [] for n in nodes}
    root_id = None
    for n in nodes:
        if n["parent_id"] is None:
            root_id = n["id"]
        else:
            children.setdefault(n["parent_id"], []).append(n["id"])
    if root_id is None:
        root_id = nodes[0]["id"]

    subtree: dict[int, int] = {}

    def _count(node_id):
        kids = children.get(node_id, [])
        if not kids:
            subtree[node_id] = 1
            return 1
        total = sum(_count(k) for k in kids)
        subtree[node_id] = total
        return total

    _count(root_id)
    positions = {root_id: (0.0, 0.0)}
    def _place(node_id, a_start, a_end, depth):
        kids = children.get(node_id, [])
        if not kids:
            return
        span = a_end - a_start
        total_weight = subtree[node_id] or 1
        cursor = a_start
        for k in kids:
            weight = subtree[k]
            k_span = span * (weight / total_weight)
            angle = cursor + k_span / 2
            r = ring * depth
            positions[k] = (r * math.cos(angle), r * math.sin(angle))
            _place(k, cursor, cursor + k_span, depth + 1)
            cursor += k_span

    _place(root_id, 0.0, 2 * math.pi, 1)
    if rotation:
        cos_a, sin_a = math.cos(rotation), math.sin(rotation)
        positions = {
            node_id: (x * cos_a - y * sin_a, x * sin_a + y * cos_a)
            for node_id, (x, y) in positions.items()
        }
    return positions


def _compute_graph_layout(nodes: list[dict]) -> dict[int, tuple[float, float]]:
    """Branch-aware radial layout with room between generations for motion."""
    return _compute_radial_layout(nodes, ring=108, rotation=-math.pi / 2)


def _graph_iterations_for(node_count: int) -> int:
    if node_count <= 100:
        return 200
    if node_count <= 300:
        return 80
    if node_count <= 600:
        return 30
    return 12


def _compute_force_directed_layout(
    nodes: list[dict], iterations: int = 200, seed: int = 42
) -> dict[int, tuple[float, float]]:
    """Fruchterman-Reingold force-directed layout. Deterministic (seeded)."""
    n = len(nodes)
    if n == 0:
        return {}
    if n == 1:
        return {nodes[0]["id"]: (0.0, 0.0)}

    rng = random.Random(seed)
    ids = [n["id"] for n in nodes]
    edges = [(n["id"], n["parent_id"]) for n in nodes if n["parent_id"] is not None]

    area = 300.0 * 300.0 * max(1, n)
    k = math.sqrt(area / n)

    positions: dict[int, list[float]] = {}
    for i, node_id in enumerate(ids):
        angle = (i / n) * 2 * math.pi
        r = 10 + rng.random() * 10
        positions[node_id] = [r * math.cos(angle), r * math.sin(angle)]

    temperature = k * math.sqrt(n) * 0.1

    for _ in range(iterations):
        disp = {nid: [0.0, 0.0] for nid in ids}

        for i in range(n):
            for j in range(i + 1, n):
                a, b = ids[i], ids[j]
                dx = positions[a][0] - positions[b][0]
                dy = positions[a][1] - positions[b][1]
                dist = math.sqrt(dx * dx + dy * dy) or 0.01
                force = (k * k) / dist
                fx, fy = (dx / dist) * force, (dy / dist) * force
                disp[a][0] += fx
                disp[a][1] += fy
                disp[b][0] -= fx
                disp[b][1] -= fy

        for a, b in edges:
            if a not in positions or b not in positions:
                continue
            dx = positions[a][0] - positions[b][0]
            dy = positions[a][1] - positions[b][1]
            dist = math.sqrt(dx * dx + dy * dy) or 0.01
            force = (dist * dist) / k
            fx, fy = (dx / dist) * force, (dy / dist) * force
            disp[a][0] -= fx
            disp[a][1] -= fy
            disp[b][0] += fx
            disp[b][1] += fy

        for nid in ids:
            dx, dy = disp[nid]
            dist = math.sqrt(dx * dx + dy * dy) or 0.01
            capped = min(dist, temperature)
            positions[nid][0] += (dx / dist) * capped
            positions[nid][1] += (dy / dist) * capped

        temperature *= 0.97

    return {nid: (positions[nid][0], positions[nid][1]) for nid in ids}


# ═══════════════════════════════════════════════════════════════════
# Workers
# ═══════════════════════════════════════════════════════════════════


class PreviewImageFetchWorker(QThread):
    """Fetches one image's bytes for the small Post Preview panel."""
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
    """Fetches a blog's avatar bytes, disk-cached."""
    avatar_ready = Signal(str, bytes)

    AVATAR_SIZE = 64
    REQUEST_TIMEOUT = 8

    def __init__(self, blog_names: list[str]):
        super().__init__()
        self.blog_names = blog_names

    def run(self):
        cache_dir = _avatar_cache_dir()
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass

        for blog in self.blog_names:
            if self.isInterruptionRequested():
                return

            safe = "".join(c for c in blog if c.isalnum() or c in ("-", "_")) or "unknown"
            cache_file = cache_dir / f"{safe}.img"

            if cache_file.exists():
                try:
                    data = cache_file.read_bytes()
                    if data:
                        self.avatar_ready.emit(blog, data)
                        continue
                except Exception:
                    pass

            try:
                url = f"https://api.tumblr.com/v2/blog/{blog}.tumblr.com/avatar/{self.AVATAR_SIZE}"
                resp = requests.get(url, timeout=self.REQUEST_TIMEOUT, allow_redirects=True)
                if resp.status_code == 200 and resp.content:
                    self.avatar_ready.emit(blog, resp.content)
                    try:
                        cache_file.write_bytes(resp.content)
                    except Exception:
                        pass
            except Exception:
                continue


class NotesDownloadWorker(QThread):
    """
    Downloads a post's notes, persisting every page to the local DB.
    Resumable: if a previous run stopped mid-way, we continue from the
    saved cursor instead of re-fetching from scratch.

    Uses the consumer key directly (no full OAuth needed for reading
    public posts), so it doesn't touch the config singleton.
    """
    progress = Signal(int, int)
    log_message = Signal(str)
    download_complete = Signal(dict)
    error_occurred = Signal(str)

    def __init__(self, blog_name: str, post_id: str, notes_db: NotesDatabase):
        super().__init__()
        self.blog_name = blog_name
        self.post_id = post_id
        self.notes_db = notes_db
        self._stop_requested = False

    def stop(self):
        self._stop_requested = True

    def run(self):
        cfg = get_config()
        consumer_key = cfg.get("tumblr_consumer_key", "")
        if not consumer_key:
            self.error_occurred.emit("Tumblr consumer key not configured.")
            return

        try:
            # Fetch post metadata
            resp = requests.get(
                f"https://api.tumblr.com/v2/blog/{self.blog_name}.tumblr.com/posts",
                params={"api_key": consumer_key, "id": self.post_id, "npf": True, "notes_info": True},
                timeout=30,
            )
            resp.raise_for_status()
            posts = resp.json().get("response", {}).get("posts", [])
            if not posts:
                self.error_occurred.emit(f"Post {self.post_id} not found.")
                return
            post = posts[0]

            progress_state = self.notes_db.get_progress(self.post_id)
            if progress_state:
                before_timestamp = progress_state["before_timestamp"]
                total_reported = progress_state["total_notes_reported"] or post.get("note_count", 0)
                notes_fetched = self.notes_db.get_notes_count(self.post_id)
                if progress_state["is_complete"]:
                    self.log_message.emit(f"Already have {notes_fetched} notes — checking for new...")
                    before_timestamp = None
                else:
                    self.log_message.emit(f"Resuming — {notes_fetched} notes cached.")
            else:
                before_timestamp = None
                total_reported = post.get("note_count", 0)
                notes_fetched = 0

            self.progress.emit(notes_fetched, total_reported)
            is_complete = False

            while not self._stop_requested:
                params = {
                    "api_key": consumer_key,
                    "id": self.post_id,
                    "mode": "all",
                }
                if before_timestamp:
                    params["before_timestamp"] = before_timestamp

                notes_resp = requests.get(
                    f"https://api.tumblr.com/v2/blog/{self.blog_name}.tumblr.com/notes",
                    params=params, timeout=30,
                )
                notes_resp.raise_for_status()
                data = notes_resp.json().get("response", {})
                page_notes = data.get("notes", [])
                if not page_notes:
                    is_complete = True
                    break

                self.notes_db.save_notes_batch(self.post_id, page_notes)
                notes_fetched = self.notes_db.get_notes_count(self.post_id)
                if data.get("total_notes"):
                    total_reported = data["total_notes"]

                self.notes_db.save_progress(
                    self.post_id, before_timestamp, total_reported, notes_fetched, False
                )
                self.progress.emit(notes_fetched, total_reported)

                next_link = data.get("_links", {}).get("next")
                if not next_link:
                    is_complete = True
                    break
                before_timestamp = next_link.get("query_params", {}).get("before_timestamp")
                if not before_timestamp:
                    is_complete = True
                    break

            self.notes_db.save_progress(
                self.post_id, before_timestamp, total_reported, notes_fetched, is_complete
            )

            if self._stop_requested:
                self.log_message.emit(f"Stopped — {notes_fetched} notes cached.")

            stored = self.notes_db.get_reblog_notes(self.post_id)
            nodes, max_depth = build_reblog_tree(post, stored)

            self.download_complete.emit({
                "post_id": self.post_id,
                "note_count": total_reported,
                "total_reblogs": len(nodes) - 1 if nodes else 0,
                "chain_depth": max_depth,
                "reblog_chain": nodes,
                "post_url": post.get("post_url", ""),
                "preview": extract_preview(post),
                "is_complete": is_complete,
                "notes_fetched": notes_fetched,
            })

        except Exception as exc:
            import traceback
            traceback.print_exc()
            self.error_occurred.emit(str(exc))


# ═══════════════════════════════════════════════════════════════════
# Graph items
# ═══════════════════════════════════════════════════════════════════


class ReblogGraphView(QGraphicsView):
    """Graph view with wheel zoom, background panning, and empty-click deselection."""

    def __init__(self, scene, host_widget=None, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._zoom = 1.0
        self._host = host_widget
        self._pan_position = None

    def wheelEvent(self, event):
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        new_zoom = self._zoom * factor
        if 0.15 <= new_zoom <= 4.0:
            self.scale(factor, factor)
            self._zoom = new_zoom

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.itemAt(event.position().toPoint()) is None:
            if self._host is not None:
                self._host._deselect_all()
            self._pan_position = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._pan_position is not None:
            current = event.position().toPoint()
            delta = current - self._pan_position
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            self._pan_position = current
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._pan_position is not None:
            self._pan_position = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class ReblogNodeItem(QGraphicsEllipseItem):
    """A clickable blog node. Color indicates original/added/plain reblog."""
    RADIUS = 12
    ROOT_RADIUS = 18

    def __init__(self, node_data: dict, host_widget, is_root: bool = False):
        radius = self.ROOT_RADIUS if is_root else self.RADIUS
        super().__init__(-radius, -radius, radius * 2, radius * 2)
        self.node_data = node_data
        self._host = host_widget
        self._selected = False
        self._hovered = False
        self._on_path = False

        if is_root:
            color = COLOR_ORIGINAL
        elif node_data.get("has_added_content"):
            color = COLOR_ADDED
        else:
            color = COLOR_PLAIN

        self.setBrush(QBrush(color))
        self.setZValue(2)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAcceptHoverEvents(True)
        if host_widget._layout_mode == "graph" and node_data.get("parent_id") is not None:
            self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
            self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self._make_name_label()
        self._update_tooltip()
        self._update_pen()

    def _make_name_label(self):
        """Create a compact name chip that appears on hover or selection."""
        blog = self.node_data.get("blog_name", "Unknown")
        self.name_text = QGraphicsSimpleTextItem(blog, self)
        self.name_text.setBrush(QBrush(QColor("#cdd6f4")))
        self.name_text.setZValue(4)
        self.name_text.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.name_text.setAcceptHoverEvents(False)

        text_rect = self.name_text.boundingRect()
        max_width = 220
        if text_rect.width() > max_width:
            self.name_text.setText(blog[:28] + "…")
            text_rect = self.name_text.boundingRect()
        pad_x, pad_y = 7, 4
        x = (self.ROOT_RADIUS if self.node_data.get("parent_id") is None else self.RADIUS) + 7
        self.name_text.setPos(x + pad_x, -text_rect.height() / 2)
        self.name_bg = QGraphicsRectItem(
            x, -text_rect.height() / 2 - pad_y,
            text_rect.width() + 2 * pad_x,
            text_rect.height() + 2 * pad_y,
            self,
        )
        self.name_bg.setBrush(QBrush(QColor("#242436")))
        self.name_bg.setPen(QPen(QColor("#585b70"), 1))
        self.name_bg.setZValue(3)
        self.name_bg.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.name_bg.setAcceptHoverEvents(False)
        self.name_bg.hide()
        self.name_text.hide()

    def _update_tooltip(self):
        blog = self.node_data.get("blog_name", "Unknown")
        ts = self.node_data.get("timestamp", "")
        lines = [blog, ts]
        if self.node_data.get("has_added_content") and self.node_data.get("content"):
            snippet = self.node_data["content"][:80]
            if len(self.node_data["content"]) > 80:
                snippet += "..."
            lines.append(f'"{snippet}"')
        self.setToolTip("\n".join(l for l in lines if l))

    def _update_pen(self):
        if self._selected:
            self.setPen(QPen(COLOR_SELECTED_RING, 3))
        elif self._hovered:
            self.setPen(QPen(COLOR_HOVER_RING, 2.5))
        elif self._on_path:
            self.setPen(QPen(COLOR_PATH, 2.5))
        else:
            self.setPen(QPen(QColor("#1e1e2e"), 2))
        show_name = self._selected or self._hovered
        self.name_bg.setVisible(show_name)
        self.name_text.setVisible(show_name)

    def set_selected_state(self, selected: bool):
        self._selected = selected
        self._update_pen()

    def set_path_state(self, on_path: bool):
        self._on_path = on_path
        self._update_pen()

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            if (
                self._host._layout_mode == "graph"
                and not self._host._graph_tick_active
                and self.node_data.get("parent_id") is not None
            ):
                self._host._graph_base_positions[self.node_data["id"]] = (
                    value.x(), value.y()
                )
            self._host._update_edges_for_node(self.node_data["id"])
        return super().itemChange(change, value)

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

    def mousePressEvent(self, event):
        self._host._on_node_clicked(self.node_data, self)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        self._host._open_node_url(self.node_data)
        super().mouseDoubleClickEvent(event)


# ═══════════════════════════════════════════════════════════════════
# Main widget
# ═══════════════════════════════════════════════════════════════════


class ReblogWebWidget(QWidget):
    """Reblog web visualization tab."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._archiver = None
        self._current_post_id: str | None = None
        self._reblog_data: dict | None = None
        self._download_worker: NotesDownloadWorker | None = None
        self._is_refresh_run = False
        self._layout_mode = "tree"
        self._notes_db = NotesDatabase(_notes_db_path())
        self._node_items: dict = {}
        self._edge_items: dict = {}
        self._selected_node_id: int | None = None
        self._highlighted_path_ids: set[int] = set()
        self._graph_base_positions: dict[int, tuple[float, float]] = {}
        self._graph_tick_active = False
        self._graph_animation_started = 0.0
        self._preview_post_url: str | None = None
        self._preview_worker: PreviewImageFetchWorker | None = None
        self._avatar_cache: dict[str, QPixmap] = {}
        self._avatar_worker: AvatarFetchWorker | None = None
        self._graph_animation_timer = QTimer(self)
        self._graph_animation_timer.setInterval(40)
        self._graph_animation_timer.timeout.connect(self._animate_graph_nodes)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        controls = QHBoxLayout()
        self.status_label = QLabel("Select a post and click 'Fetch Reblogs'")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        controls.addWidget(self.status_label, stretch=1)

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

        self.stop_btn = QPushButton("⏹ Stop")
        self.stop_btn.clicked.connect(self._stop_download)
        self.stop_btn.setEnabled(False)
        self.stop_btn.hide()
        controls.addWidget(self.stop_btn)

        controls.addWidget(QLabel("Layout:"))
        self.layout_combo = QComboBox()
        self.layout_combo.addItem("🌳 Tree", "tree")
        self.layout_combo.addItem("🌐 Graph", "graph")
        self.layout_combo.currentIndexChanged.connect(self._on_layout_changed)
        controls.addWidget(self.layout_combo)

        layout.addLayout(controls)

        self.download_progress = QProgressBar()
        self.download_progress.setRange(0, 100)
        self.download_progress.setFixedHeight(16)
        self.download_progress.hide()
        layout.addWidget(self.download_progress)

        splitter = QSplitter(Qt.Orientation.Horizontal)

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
        self.graph_view.setToolTip("Scroll to zoom · drag empty canvas space to pan")

        self.placeholder_label = QLabel("🔗 Select a post and click 'Fetch Reblogs'")
        self.placeholder_label.setStyleSheet(
            "QLabel { color: #6c7086; font-size: 14px; padding: 40px; }"
        )
        self.placeholder_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        tree_layout.addWidget(self.placeholder_label)
        tree_layout.addWidget(self.graph_view)
        self.graph_view.hide()
        splitter.addWidget(tree_container)

        details_scroll = QScrollArea()
        details_scroll.setWidgetResizable(True)
        details_scroll.setMaximumWidth(300)
        details_scroll.setFrameShape(QFrame.Shape.NoFrame)
        details_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        details = QWidget()
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(8, 0, 8, 8)
        details_layout.setSpacing(8)

        # Selected node info
        info_group = QGroupBox("Selected Reblogger")
        info_layout = QVBoxLayout(info_group)
        header = QHBoxLayout()

        self.info_avatar_label = QLabel()
        self.info_avatar_label.setFixedSize(40, 40)
        self.info_avatar_label.setStyleSheet("background-color: #313244; border-radius: 20px;")
        header.addWidget(self.info_avatar_label)

        text_col = QVBoxLayout()
        text_col.setSpacing(0)
        self.info_blog_label = QLabel("No selection")
        self.info_blog_label.setStyleSheet(
            "color: #cdd6f4; font-size: 13px; font-weight: 600;"
        )
        text_col.addWidget(self.info_blog_label)
        self.info_timestamp_label = QLabel("")
        self.info_timestamp_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        text_col.addWidget(self.info_timestamp_label)
        header.addLayout(text_col)
        header.addStretch()
        info_layout.addLayout(header)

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
        for color, label in [
            ("🟡", "Original post"),
            ("🟢", "Added content"),
            ("🔵", "Reblog (no added)"),
            ("🩵", "Selected"),
        ]:
            item = QLabel(f"{color} {label}")
            item.setStyleSheet("color: #a6adc8; font-size: 11px;")
            legend_layout.addWidget(item)
        hint = QLabel(
            "Scroll to zoom · drag empty canvas space to pan · hover for names · "
            "click to select a chain · drag nodes in Graph layout · double-click to open on Tumblr"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #6c7086; font-size: 10px; margin-top: 4px;")
        legend_layout.addWidget(hint)
        details_layout.addWidget(legend_group)

        # Post preview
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
        self.preview_label.mousePressEvent = (
            lambda e: self._open_url_in_browser(self._preview_post_url)
        )
        preview_layout.addWidget(self.preview_label, alignment=Qt.AlignmentFlag.AlignHCenter)
        preview_hint = QLabel("Click to open on Tumblr")
        preview_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_hint.setStyleSheet("color: #6c7086; font-size: 10px;")
        preview_layout.addWidget(preview_hint)
        details_layout.addWidget(preview_group)

        details_layout.addStretch()
        details_scroll.setWidget(details)
        splitter.addWidget(details_scroll)
        splitter.setSizes([500, 300])
        layout.addWidget(splitter)

    # ── Public API ───────────────────────────────────────────────

    def set_archiver(self, archiver):
        self._archiver = archiver

    def on_profile_changed(self, name: str):
        self.refresh()

    def refresh(self):
        self._current_post_id = None
        self._reblog_data = None
        self.post_id_input.clear()
        self._show_placeholder("Select a post from the Gallery or enter a Post ID")
        self._clear_details()

    def load_post(self, post_id: str):
        """Called from Gallery when a post is selected. Does NOT auto-fetch."""
        if not post_id:
            return
        self._current_post_id = post_id
        self.post_id_input.setText(post_id)
        self._show_placeholder(
            f"Post {post_id} selected — click 'Fetch Reblogs' to load its web."
        )
        self.status_label.setText(f"📌 Selected post {post_id} — ready to fetch")

    # ── Fetch flow ───────────────────────────────────────────────

    def _do_fetch(self, post_id: str, is_refresh: bool = False):
        if not self._archiver:
            QMessageBox.warning(self, "No Archiver", "Archiver not set.")
            return

        blog = self._archiver.get_current_blog()
        if not blog:
            QMessageBox.warning(self, "No Blog", "Select a blog profile first.")
            return

        self._is_refresh_run = is_refresh
        self.fetch_btn.setEnabled(False)
        self.refresh_notes_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.stop_btn.show()
        self.download_progress.setValue(0)
        self.download_progress.show()
        self.status_label.setText(f"Fetching notes for post {post_id}...")

        self._download_worker = NotesDownloadWorker(blog, post_id, self._notes_db)
        self._download_worker.progress.connect(self._on_progress)
        self._download_worker.log_message.connect(self.status_label.setText)
        self._download_worker.download_complete.connect(self._on_complete)
        self._download_worker.error_occurred.connect(self._on_error)
        self._download_worker.start()

    def _fetch_reblogs(self):
        raw_post_id = self.post_id_input.text().strip()
        if not raw_post_id:
            QMessageBox.information(self, "No Post ID", "Enter a post ID or select one in Gallery.")
            return
        matches = re.findall(r"(?<!\d)\d{10,}(?!\d)", raw_post_id)
        if not matches:
            QMessageBox.warning(
                self,
                "Invalid Post ID",
                "Enter a Tumblr post ID made of digits. You can paste a labeled value such as 'Post ID: 123…'; TCM will use the ID.",
            )
            return
        post_id = matches[-1]
        self.post_id_input.setText(post_id)
        self._current_post_id = post_id
        self._do_fetch(post_id)

    def _refresh_notes(self):
        if not self._current_post_id:
            QMessageBox.information(self, "No Post", "Fetch a post first.")
            return
        self._do_fetch(self._current_post_id, is_refresh=True)

    def _stop_download(self):
        if self._download_worker and self._download_worker.isRunning():
            self._download_worker.stop()
            self.stop_btn.setEnabled(False)
            self.status_label.setText("Stopping...")

    def _on_progress(self, fetched: int, total: int):
        if total > 0:
            self.download_progress.setValue(max(0, min(100, int(fetched / total * 100))))
            self.status_label.setText(f"Downloading notes... {fetched:,} / {total:,}")
        else:
            self.status_label.setText(f"Downloading notes... {fetched:,} fetched")

    def _on_complete(self, data: dict):
        self.fetch_btn.setEnabled(True)
        self.refresh_notes_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.stop_btn.hide()
        self.download_progress.hide()

        if data.get("post_id") != self._current_post_id:
            return

        self._reblog_data = data
        if not data.get("reblog_chain"):
            self._show_placeholder("No reblog data found.")
            return

        self._render_tree(data["reblog_chain"])
        self._update_preview(data)
        self.stats_total_label.setText(f"Total reblogs: {data.get('total_reblogs', 0)}")
        self.stats_chain_label.setText(f"Chain depth: {data.get('chain_depth', 0)}")
        self.stats_notes_label.setText(f"Notes: {data.get('note_count', 0)}")
        self.status_label.setText(
            f"✅ Loaded post {self._current_post_id} — "
            f"{data.get('notes_fetched', 0):,} notes cached"
        )

    def _on_error(self, msg: str):
        self.fetch_btn.setEnabled(True)
        self.refresh_notes_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.stop_btn.hide()
        self.download_progress.hide()
        self.status_label.setText(f"❌ {msg}")
        QMessageBox.warning(self, "Error", f"Failed to fetch reblogs: {msg}")

    # ── Rendering ────────────────────────────────────────────────

    def _on_layout_changed(self):
        self._layout_mode = self.layout_combo.currentData()
        if self._reblog_data and self._reblog_data.get("reblog_chain"):
            self._render_tree(self._reblog_data["reblog_chain"])

    def _render_tree(self, chain: list[dict]):
        self._graph_animation_timer.stop()
        self.graph_scene.clear()
        self._node_items = {}
        self._edge_items = {}
        self._selected_node_id = None
        self._highlighted_path_ids = set()
        self._clear_selection_info()

        if not chain:
            self._show_placeholder("No data.")
            return

        self.placeholder_label.hide()
        self.graph_view.show()

        use_graph = self._layout_mode == "graph" and len(chain) <= MAX_GRAPH_LAYOUT_NODES
        positions = (
            _compute_graph_layout(chain)
            if use_graph
            else _compute_radial_layout(chain)
        )
        self._graph_base_positions = dict(positions) if use_graph else {}
        if self._layout_mode == "graph" and not use_graph:
            self.status_label.setText(
                f"⚠ Graph skipped for {len(chain)} nodes (>{MAX_GRAPH_LAYOUT_NODES}); using Tree"
            )

        for node in chain:
            pid = node.get("parent_id")
            if pid is None or pid not in positions:
                continue
            x1, y1 = positions[pid]
            x2, y2 = positions[node["id"]]
            edge = QGraphicsLineItem(x1, y1, x2, y2)
            edge.setPen(QPen(COLOR_EDGE, 1.6))
            edge.setZValue(0)
            self.graph_scene.addItem(edge)

            # A small arrow marks the direction from parent to reblog.
            dx, dy = x2 - x1, y2 - y1
            distance = math.hypot(dx, dy) or 1.0
            ux, uy = dx / distance, dy / distance
            px, py = -uy, ux
            tip_x, tip_y = x1 + dx * 0.68, y1 + dy * 0.68
            base_x, base_y = tip_x - ux * 8, tip_y - uy * 8
            arrow = QGraphicsPolygonItem(QPolygonF([
                QPointF(tip_x, tip_y),
                QPointF(base_x + px * 4, base_y + py * 4),
                QPointF(base_x - px * 4, base_y - py * 4),
            ]))
            arrow.setBrush(QBrush(COLOR_EDGE_ARROW))
            arrow.setPen(QPen(COLOR_EDGE_ARROW, 0.5))
            arrow.setZValue(1)
            self.graph_scene.addItem(arrow)
            self._edge_items[node["id"]] = (edge, arrow)

        for node in chain:
            x, y = positions[node["id"]]
            is_root = node.get("parent_id") is None
            item = ReblogNodeItem(node, self, is_root=is_root)
            item.setPos(x, y)
            self.graph_scene.addItem(item)
            self._node_items[node["id"]] = item

        if use_graph and len(chain) > 1:
            self._graph_animation_started = time.monotonic()
            self._graph_animation_timer.start()

        rect = self.graph_scene.itemsBoundingRect()
        margin = 40
        rect = rect.adjusted(-margin, -margin, margin, margin)
        # Keep an invisible panning margin around the web so background
        # dragging still works when the graph itself fits the viewport.
        overscan = max(rect.width(), rect.height(), 1) * 6
        self.graph_scene.setSceneRect(rect.adjusted(-overscan, -overscan, overscan, overscan))
        self.graph_view.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        self.graph_view._zoom = 1.0

    def _animate_graph_nodes(self):
        """Gently drift graph nodes around their branch-aware resting positions."""
        if self._layout_mode != "graph" or not self._graph_base_positions:
            self._graph_animation_timer.stop()
            return

        elapsed = time.monotonic() - self._graph_animation_started
        self._graph_tick_active = True
        try:
            for node_id, (base_x, base_y) in self._graph_base_positions.items():
                item = self._node_items.get(node_id)
                if item is None or item.node_data.get("parent_id") is None:
                    continue  # Keep the original post anchored.

                phase = node_id * 2.399963229728653
                drift_x = 16 * (
                    math.sin(elapsed * 0.67 + phase)
                    + 0.28 * math.sin(elapsed * 0.39 + phase * 1.7)
                )
                drift_y = 16 * (
                    math.cos(elapsed * 0.59 + phase * 1.3)
                    + 0.28 * math.cos(elapsed * 0.43 + phase)
                )
                target = QPointF(base_x + drift_x, base_y + drift_y)
                current = item.pos()
                # Ease toward each point so the web floats instead of jittering.
                item.setPos(current + (target - current) * 0.12)
        finally:
            self._graph_tick_active = False

    def _update_edges_for_node(self, node_id: int):
        """Keep incoming and outgoing links attached while a graph node is dragged."""
        for child_id, child_item in self._node_items.items():
            parent_id = child_item.node_data.get("parent_id")
            if child_id != node_id and parent_id != node_id:
                continue
            if parent_id not in self._node_items:
                continue
            parent_pos = self._node_items[parent_id].pos()
            child_pos = child_item.pos()
            edge_items = self._edge_items.get(child_id)
            if not edge_items:
                continue
            edge, arrow = edge_items
            x1, y1 = parent_pos.x(), parent_pos.y()
            x2, y2 = child_pos.x(), child_pos.y()
            edge.setLine(x1, y1, x2, y2)
            dx, dy = x2 - x1, y2 - y1
            distance = math.hypot(dx, dy) or 1.0
            ux, uy = dx / distance, dy / distance
            px, py = -uy, ux
            tip_x, tip_y = x1 + dx * 0.68, y1 + dy * 0.68
            base_x, base_y = tip_x - ux * 8, tip_y - uy * 8
            arrow.setPolygon(QPolygonF([
                QPointF(tip_x, tip_y),
                QPointF(base_x + px * 4, base_y + py * 4),
                QPointF(base_x - px * 4, base_y - py * 4),
            ]))

    def _update_preview(self, data: dict):
        self._preview_post_url = data.get("post_url", "")
        if self._preview_worker and self._preview_worker.isRunning():
            self._preview_worker.requestInterruption()

        preview = data.get("preview") or {"type": "none"}
        ptype = preview.get("type")

        if ptype in ("image", "video") and preview.get("url"):
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText("Loading preview...")
            self._preview_worker = PreviewImageFetchWorker(preview["url"])
            self._preview_worker.image_ready.connect(self._on_preview_ready)
            self._preview_worker.start()
        elif ptype == "text":
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText(f"📝 {preview.get('text', 'Text post')}")
        else:
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText("No preview available")

    def _on_preview_ready(self, data: bytes):
        pixmap = QPixmap()
        if not pixmap.loadFromData(data):
            return
        scaled = pixmap.scaled(
            196, 196,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.preview_label.setText("")
        self.preview_label.setPixmap(scaled)

    # ── Selection / interaction ─────────────────────────────────

    def _clear_selection_highlight(self):
        prev = self._node_items.get(self._selected_node_id)
        if prev:
            prev.set_selected_state(False)
        for node_id in self._highlighted_path_ids:
            item = self._node_items.get(node_id)
            if item:
                item.set_path_state(False)
            edge_items = self._edge_items.get(node_id)
            if edge_items:
                edge, arrow = edge_items
                edge.setPen(QPen(COLOR_EDGE, 1.6))
                arrow.setBrush(QBrush(COLOR_EDGE_ARROW))
                arrow.setPen(QPen(COLOR_EDGE_ARROW, 0.5))
        self._highlighted_path_ids.clear()
        self._selected_node_id = None

    def _clear_selection_info(self):
        self.info_blog_label.setText("No selection")
        self.info_timestamp_label.setText("")
        self.info_content_label.setText("")
        self.info_added_label.setText("")
        self.info_avatar_label.setPixmap(QPixmap())
        self.open_url_btn.setEnabled(False)

    def _clear_details(self):
        self._clear_selection_info()
        self.stats_total_label.setText("Total reblogs: 0")
        self.stats_chain_label.setText("Chain depth: 0")
        self.stats_notes_label.setText("Notes: 0")

    def _deselect_all(self):
        self._clear_selection_highlight()
        self._clear_selection_info()

    def _load_avatar_for_selection(self, blog_name: str):
        cached = self._avatar_cache.get(blog_name)
        if cached is not None:
            self.info_avatar_label.setPixmap(_make_circular_pixmap(cached, 40))
            return

        self.info_avatar_label.setPixmap(QPixmap())
        if self._avatar_worker and self._avatar_worker.isRunning():
            self._avatar_worker.requestInterruption()

        self._avatar_worker = AvatarFetchWorker([blog_name])
        self._avatar_worker.avatar_ready.connect(self._on_avatar_ready)
        self._avatar_worker.start()

    def _on_avatar_ready(self, blog_name: str, data: bytes):
        pixmap = QPixmap()
        if not pixmap.loadFromData(data):
            return
        self._avatar_cache[blog_name] = pixmap
        if self._selected_node_id is not None:
            item = self._node_items.get(self._selected_node_id)
            if item and item.node_data.get("blog_name") == blog_name:
                self.info_avatar_label.setPixmap(_make_circular_pixmap(pixmap, 40))

    def _on_node_clicked(self, node: dict, item: ReblogNodeItem):
        self._clear_selection_highlight()
        self._selected_node_id = node["id"]
        item.set_selected_state(True)

        nodes_by_id = {entry["id"]: entry for entry in self._reblog_data.get("reblog_chain", [])}
        current = node
        while current:
            current_id = current.get("id")
            if current_id is None:
                break
            self._highlighted_path_ids.add(current_id)
            path_item = self._node_items.get(current_id)
            if path_item and current_id != node["id"]:
                path_item.set_path_state(True)
            edge_items = self._edge_items.get(current_id)
            if edge_items:
                edge, arrow = edge_items
                edge.setPen(QPen(COLOR_EDGE_SELECTED, 2.6))
                arrow.setBrush(QBrush(COLOR_EDGE_SELECTED))
                arrow.setPen(QPen(COLOR_EDGE_SELECTED, 0.5))
            parent_id = current.get("parent_id")
            current = nodes_by_id.get(parent_id) if parent_id is not None else None

        blog = node.get("blog_name", "Unknown")
        ts = node.get("timestamp", "")
        content = node.get("content", "")
        post_url = node.get("post_url", "")

        self.info_blog_label.setText(f"📌 {blog}")
        self.info_timestamp_label.setText(f"📅 {ts}" if ts else "")
        self.info_content_label.setText("")
        self.info_added_label.setText("")

        if content:
            snippet = content[:200] + ("..." if len(content) > 200 else "")
            self.info_content_label.setText(f"📝 {snippet}")
        if node.get("has_added_content"):
            self.info_added_label.setText("✅ Added original content")

        self.open_url_btn.setEnabled(bool(post_url and "tumblr.com" in post_url))
        self._load_avatar_for_selection(blog)

    def _open_selected_url(self):
        if self._selected_node_id is None:
            return
        item = self._node_items.get(self._selected_node_id)
        if item:
            self._open_node_url(item.node_data)

    def _open_node_url(self, node: dict):
        self._open_url_in_browser(node.get("post_url", ""))

    @staticmethod
    def _open_url_in_browser(url: str):
        if not (url and "tumblr.com" in url):
            return
        try:
            system = platform.system()
            if system == "Darwin":
                subprocess.Popen(["open", url])
            elif system == "Windows":
                os.startfile(url)  # noqa: S606
            else:
                subprocess.Popen(["xdg-open", url])
        except OSError:
            pass

    def _show_placeholder(self, message: str):
        self._graph_animation_timer.stop()
        if self._preview_worker and self._preview_worker.isRunning():
            self._preview_worker.requestInterruption()
        if self._avatar_worker and self._avatar_worker.isRunning():
            self._avatar_worker.requestInterruption()
        self._preview_post_url = None
        self.preview_label.setPixmap(QPixmap())
        self.preview_label.setText("No preview yet")
        self.info_avatar_label.setPixmap(QPixmap())
        self.graph_scene.clear()
        self._node_items = {}
        self._edge_items = {}
        self._selected_node_id = None
        self._highlighted_path_ids = set()
        self.graph_view.hide()
        self.placeholder_label.setText(message)
        self.placeholder_label.show()
