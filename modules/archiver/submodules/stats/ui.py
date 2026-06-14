"""
Stats sub-module UI — per-blog analytics.
Clean card-based layout with no charts.
"""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
    QGridLayout,
)

from modules.archiver.database import ArchiverDatabase


CARD_STYLE = """
    QWidget#statCard {
        background-color: #313244;
        border-radius: 8px;
        border: 1px solid #45475a;
    }
    QWidget#statCard:hover {
        border: 1px solid #585b70;
    }
"""


class StatCard(QWidget):
    """A single statistic card."""

    def __init__(self, icon: str, label: str, value: str, accent: str = "#cba6f7", parent=None):
        super().__init__(parent)
        self.setObjectName("statCard")
        self.setStyleSheet(CARD_STYLE)
        self.setMinimumWidth(130)
        self.setMinimumHeight(78)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(2)

        header = QHBoxLayout()
        header.setSpacing(6)
        icon_lbl = QLabel(icon)
        icon_lbl.setStyleSheet("font-size: 15px; background: transparent;")
        header.addWidget(icon_lbl)
        title_lbl = QLabel(label)
        title_lbl.setStyleSheet("color: #a6adc8; font-size: 10px; font-weight: 500; background: transparent;")
        header.addWidget(title_lbl)
        header.addStretch()
        layout.addLayout(header)

        value_lbl = QLabel(value)
        value_lbl.setStyleSheet(f"color: {accent}; font-size: 20px; font-weight: 700; background: transparent;")
        layout.addWidget(value_lbl)


class StatsWidget(QWidget):
    """Archive stats tab — clean card layout."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._output_dir = None
        self._archiver = None
        self._current_blog = None
        self._setup_ui()

    def _setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ── Top Bar ──────────────────────────────────────────────
        top_bar = QWidget()
        top_bar.setStyleSheet("""
            QWidget {
                background-color: #181825;
                border-bottom: 1px solid #313244;
            }
        """)
        top_bar_layout = QHBoxLayout(top_bar)
        top_bar_layout.setContentsMargins(24, 10, 24, 10)

        self.blog_label = QLabel("Select a blog profile to view stats")
        self.blog_label.setStyleSheet("color: #a6adc8; font-size: 13px; font-weight: 600; background: transparent;")
        top_bar_layout.addWidget(self.blog_label)
        top_bar_layout.addStretch()

        refresh_btn = QPushButton("🔄 Refresh")
        refresh_btn.setStyleSheet("""
            QPushButton {
                background-color: #313244; border-radius: 6px;
                padding: 5px 12px; color: #cdd6f4; font-weight: 600; font-size: 11px;
            }
            QPushButton:hover { background-color: #45475a; }
        """)
        refresh_btn.clicked.connect(self.refresh)
        top_bar_layout.addWidget(refresh_btn)

        main_layout.addWidget(top_bar)

        # ── Scrollable Content ───────────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background-color: #1e1e2e; }")

        self.content = QWidget()
        self.content.setStyleSheet("background-color: #1e1e2e;")
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setSpacing(14)
        self.content_layout.setContentsMargins(28, 18, 28, 28)

        scroll.setWidget(self.content)
        main_layout.addWidget(scroll, stretch=1)

    # ═══════════════════════════════════════════════════════════════
    # PUBLIC
    # ═══════════════════════════════════════════════════════════════

    def set_archiver(self, archiver):
        self._archiver = archiver

    def on_profile_changed(self, name: str):
        if self._archiver:
            self._output_dir = self._archiver.get_output_dir()
            self._current_blog = name
            self.blog_label.setText(f"📊 {name}")
            self.refresh()

    def refresh(self):
        """Clear and rebuild the stats display."""
        # Clear existing widgets completely
        while self.content_layout.count():
            item = self.content_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                # Clear nested layouts
                while item.layout().count():
                    sub_item = item.layout().takeAt(0)
                    if sub_item.widget():
                        sub_item.widget().deleteLater()
                item.layout().deleteLater()

        if not self._output_dir:
            self._show_empty("Select a blog profile to view stats")
            return

        db_path = Path(self._output_dir) / "downloads.db"
        if not db_path.exists():
            self._show_empty("No database found. Run a download first.")
            return

        db = ArchiverDatabase(db_path)
        status = db.get_status()

        # ── Overview ─────────────────────────────────────────────
        self.content_layout.addWidget(self._section_label("Overview"))

        total_bytes = status.get("img_bytes", 0) + status.get("vid_bytes", 0)
        total_size = (
            f"{total_bytes / 1024 / 1024:.1f} MB"
            if total_bytes < 1024 ** 3
            else f"{total_bytes / 1024 ** 3:.2f} GB"
        )

        overview = QGridLayout()
        overview.setSpacing(10)
        cards = [
            ("📷", "Images", str(status.get("total_images", 0)), "#89b4fa"),
            ("🎥", "Videos", str(status.get("total_videos", 0)), "#a6e3a1"),
            ("📄", "Posts Processed", str(status.get("total_processed", 0)), "#cba6f7"),
            ("💾", "Total Storage", total_size, "#fab387"),
            ("❌", "Failed Downloads", str(status.get("failed_count", 0)), "#f38ba8"),
        ]
        for i, (icon, label, value, accent) in enumerate(cards):
            overview.addWidget(StatCard(icon, label, value, accent), 0, i)
        self.content_layout.addLayout(overview)

        # ── Deduplication ────────────────────────────────────────
        self.content_layout.addWidget(self._section_label("Deduplication"))

        c = db.conn.cursor()
        c.execute("SELECT COUNT(DISTINCT image_url) FROM downloaded_images WHERE success = 1")
        unique_images = c.fetchone()[0]
        c.execute("SELECT COUNT(DISTINCT video_url) FROM downloaded_videos WHERE success = 1")
        unique_videos = c.fetchone()[0]
        c.execute("SELECT COALESCE(SUM(image_count), 0), COALESCE(SUM(video_count), 0) FROM processed_posts")
        total_found_images, total_found_videos = c.fetchone()

        img_skipped = max(0, total_found_images - unique_images)
        vid_skipped = max(0, total_found_videos - unique_videos)
        total_skipped = img_skipped + vid_skipped
        total_found = total_found_images + total_found_videos

        dedup = QGridLayout()
        dedup.setSpacing(10)
        dedup_cards = [
            ("⏭️", "Total Skipped", str(total_skipped), "#f9e2af"),
            ("📷", "Images Skipped", str(img_skipped), "#f9e2af"),
            ("🎥", "Videos Skipped", str(vid_skipped), "#f9e2af"),
            ("🔒", "Unique Files", str(unique_images + unique_videos), "#a6e3a1"),
            ("🛡️", "Dedup Rate",
             f"{(total_skipped / total_found * 100):.1f}%" if total_found > 0 else "N/A",
             "#cba6f7"),
        ]
        for i, (icon, label, value, accent) in enumerate(dedup_cards):
            dedup.addWidget(StatCard(icon, label, value, accent), 0, i)
        self.content_layout.addLayout(dedup)

        # ── Text Files ───────────────────────────────────────────
        self.content_layout.addWidget(self._section_label("Text Files"))

        c.execute("SELECT COUNT(*) FROM post_text")
        text_count = c.fetchone()[0]

        text_cards = QGridLayout()
        text_cards.setSpacing(10)
        cards = [
            ("📝", "Text Files Saved", str(text_count), "#a6e3a1"),
        ]
        for i, (icon, label, value, accent) in enumerate(cards):
            text_cards.addWidget(StatCard(icon, label, value, accent), 0, i)
        self.content_layout.addLayout(text_cards)

        db.close()

        # Add stretch to push everything to the top
        self.content_layout.addStretch()

    def _show_empty(self, message: str):
        empty = QLabel(message)
        empty.setStyleSheet("color: #6c7086; font-size: 15px; padding: 40px;")
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.content_layout.addWidget(empty)
        self.content_layout.addStretch()

    def _section_label(self, text: str) -> QLabel:
        label = QLabel(text.upper())
        label.setStyleSheet("""
            color: #585b70; font-size: 10px; font-weight: 700;
            letter-spacing: 1.5px; padding: 4px 0 0 0; background: transparent;
        """)
        return label