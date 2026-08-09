"""
Debug UI — real-time anomaly monitor and stats viewer.
"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .service import get_debug_service


class DebugWidget(QWidget):
    """Debug monitoring panel."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.service = get_debug_service()
        self.service.set_callback(self._on_anomaly)
        self._setup_ui()

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # ── Left: Stats ─────────────────────────────────────────
        left = QWidget()
        left.setFixedWidth(280)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)

        # Stats
        stats_group = QGroupBox("Monitoring Stats")
        stats_layout = QVBoxLayout(stats_group)
        self.stats_label = QLabel("No data yet")
        self.stats_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        stats_layout.addWidget(self.stats_label)
        left_layout.addWidget(stats_group)

        # Controls
        ctrl_group = QGroupBox("Controls")
        ctrl_layout = QVBoxLayout(ctrl_group)

        refresh_btn = QPushButton("🔄 Refresh Stats")
        refresh_btn.clicked.connect(self._refresh_stats)
        ctrl_layout.addWidget(refresh_btn)

        clear_btn = QPushButton("🗑 Clear History")
        clear_btn.clicked.connect(self._clear_history)
        ctrl_layout.addWidget(clear_btn)

        left_layout.addWidget(ctrl_group)
        left_layout.addStretch()

        layout.addWidget(left)

        # ── Right: Anomaly Feed ─────────────────────────────────
        right = QVBoxLayout()
        right.setSpacing(4)

        header = QLabel("📡 Real-Time Anomaly Feed")
        header.setStyleSheet("color: #cdd6f4; font-size: 13px; font-weight: bold;")
        right.addWidget(header)

        self.feed = QPlainTextEdit()
        self.feed.setReadOnly(True)
        self.feed.setMaximumBlockCount(2000)
        self.feed.setStyleSheet("background-color: #11111b; font-size: 11px;")
        right.addWidget(self.feed, stretch=1)

        layout.addLayout(right, stretch=1)

    def _on_anomaly(self, data: dict):
        """Handle incoming anomaly alert."""
        colors = {
            "ERROR": QColor("#f38ba8"),
            "WARNING": QColor("#f9e2af"),
            "INFO": QColor("#a6e3a1"),
        }
        color = colors.get(data.get("severity", "INFO"), QColor("#cdd6f4"))

        fmt = QTextCharFormat()
        fmt.setForeground(color)

        cursor = self.feed.textCursor()
        cursor.movePosition(QTextCursor.End)

        cat = data.get("category", "unknown")
        msg = data.get("message", "")
        post_id = data.get("post_id", "")

        line = f"[{cat}] {msg}"
        if post_id:
            line += f" (post {post_id})"

        cursor.insertText(line + "\n", fmt)
        self.feed.ensureCursorVisible()

    def _refresh_stats(self):
        """Refresh the stats display."""
        stats = self.service.get_stats()
        lines = [
            f"Batches: {stats['batches']}",
            f"Posts: {stats['posts']}",
            f"Double Videos: {stats['double_videos']}",
            f"API Errors: {stats['api_errors']}",
            f"Rate Limits: {stats['http_429s']}",
            f"New Block Types: {', '.join(stats['new_block_types']) if stats['new_block_types'] else 'None'}",
            f"CDN Domains: {len(stats['cdn_domains'])}",
            "",
            f"DB Anomalies: {stats['db_total']}",
            f"  Errors: {stats['db_errors']}",
            f"  Warnings: {stats['db_warnings']}",
        ]
        self.stats_label.setText("\n".join(lines))

    def _clear_history(self):
        """Clear all anomaly history."""
        self.service.clear_history()
        self.feed.clear()
        self._refresh_stats()

    def append_log(self, level: str, message: str):
        """Compatibility with log broadcasting."""
        pass