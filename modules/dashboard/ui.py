# tcm-modular-beta/modules/dashboard/ui.py
"""Dashboard UI - central command center for all modules."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.events import subscribe
from .worker import DashboardWorker


class DashboardWidget(QWidget):
    """Central dashboard showing status of all modules."""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.worker = None
        self._activity_buffer = []
        self._setup_ui()
        self._start_monitoring()
        self._subscribe_to_events()
    
    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        
        # Scroll area for dashboard content
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background-color: transparent; }")
        
        container = QWidget()
        container_layout = QVBoxLayout(container)
        container_layout.setSpacing(12)
        
        # ── Header with active profile ─────────────────────────
        header = self._make_header()
        container_layout.addWidget(header)
        
        # ── Status Cards Grid (2x2) ────────────────────────────
        cards_grid = QGridLayout()
        cards_grid.setSpacing(12)
        
        self.archiver_card = self._make_module_card(
            "📥 Archiver",
            "idle"
        )
        cards_grid.addWidget(self.archiver_card, 0, 0)
        
        self.publisher_card = self._make_module_card(
            "📤 Publisher",
            "idle"
        )
        cards_grid.addWidget(self.publisher_card, 0, 1)
        
        self.scraper_card = self._make_module_card(
            "🔍 Scraper",
            "idle"
        )
        cards_grid.addWidget(self.scraper_card, 1, 0)
        
        self.system_card = self._make_system_card()
        cards_grid.addWidget(self.system_card, 1, 1)
        
        container_layout.addLayout(cards_grid)
        
        # ── Quick Actions Bar ──────────────────────────────────
        actions_group = QGroupBox("Quick Actions")
        actions_group.setStyleSheet("""
            QGroupBox { 
                border: 1px solid #45475a; 
                border-radius: 8px; 
                margin-top: 8px; 
                padding-top: 16px; 
                font-weight: bold; 
            }
            QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; }
        """)
        actions_layout = QHBoxLayout(actions_group)
        
        self.quick_archiver_btn = QPushButton("▶ Start Download")
        self.quick_archiver_btn.setStyleSheet("background-color: #585b70; padding: 6px 12px;")
        self.quick_archiver_btn.clicked.connect(lambda: self._switch_to_tab("archiver"))
        actions_layout.addWidget(self.quick_archiver_btn)
        
        self.quick_publisher_btn = QPushButton("📤 Upload Queued")
        self.quick_publisher_btn.setStyleSheet("background-color: #585b70; padding: 6px 12px;")
        self.quick_publisher_btn.clicked.connect(lambda: self._switch_to_tab("publisher"))
        actions_layout.addWidget(self.quick_publisher_btn)
        
        self.quick_scraper_btn = QPushButton("🔍 Start Scraping")
        self.quick_scraper_btn.setStyleSheet("background-color: #585b70; padding: 6px 12px;")
        self.quick_scraper_btn.clicked.connect(lambda: self._switch_to_tab("scraper"))
        actions_layout.addWidget(self.quick_scraper_btn)
        
        actions_layout.addStretch()
        
        self.refresh_btn = QPushButton("🔄 Refresh Status")
        self.refresh_btn.setStyleSheet("background-color: #313244; padding: 6px 12px;")
        self.refresh_btn.clicked.connect(self._refresh_full)
        actions_layout.addWidget(self.refresh_btn)
        
        container_layout.addWidget(actions_group)
        
        # ── Recent Activity Log ─────────────────────────────────
        activity_group = QGroupBox("Recent Activity")
        activity_layout = QVBoxLayout(activity_group)
        
        self.activity_log = QLabel("No recent activity")
        self.activity_log.setStyleSheet("""
            QLabel { 
                background-color: #11111b; 
                color: #a6adc8; 
                padding: 8px; 
                border-radius: 6px;
                font-family: monospace;
                font-size: 11px;
            }
        """)
        self.activity_log.setWordWrap(True)
        self.activity_log.setMinimumHeight(100)
        self.activity_log.setAlignment(Qt.AlignTop)
        activity_layout.addWidget(self.activity_log)
        
        container_layout.addWidget(activity_group)
        
        scroll.setWidget(container)
        layout.addWidget(scroll)
    
    def _make_header(self) -> QWidget:
        """Create header with active profile and status."""
        header = QWidget()
        header.setStyleSheet("""
            QWidget { 
                background-color: #181825; 
                border-radius: 8px; 
                padding: 8px; 
            }
        """)
        layout = QHBoxLayout(header)
        
        self.active_profile_label = QLabel("Active Blog: --")
        self.active_profile_label.setStyleSheet("font-size: 14px; font-weight: bold; color: #cba6f7;")
        layout.addWidget(self.active_profile_label)
        
        layout.addStretch()
        
        self.global_status_label = QLabel("● System Ready")
        self.global_status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")
        layout.addWidget(self.global_status_label)
        
        return header
    
    def _make_module_card(self, title: str, status: str) -> QGroupBox:
        """Create a status card for a module."""
        card = QGroupBox(title)
        card.setStyleSheet("""
            QGroupBox { 
                background-color: #1e1e2e; 
                border: 1px solid #45475a; 
                border-radius: 8px; 
                padding: 12px; 
                min-height: 140px;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #cba6f7; }
        """)
        
        layout = QVBoxLayout(card)
        
        # Status indicator
        status_layout = QHBoxLayout()
        self.status_indicator = QLabel("⚪")
        self.status_indicator.setStyleSheet("font-size: 16px;")
        status_layout.addWidget(self.status_indicator)
        
        self.status_text = QLabel("Idle")
        self.status_text.setStyleSheet("color: #6c7086; font-size: 12px;")
        status_layout.addWidget(self.status_text)
        status_layout.addStretch()
        layout.addLayout(status_layout)
        
        # Stats area
        self.stats_label = QLabel("No data")
        self.stats_label.setStyleSheet("color: #cdd6f4; font-size: 13px; padding: 4px 0;")
        self.stats_label.setWordWrap(True)
        layout.addWidget(self.stats_label)
        
        # Progress bar (for active operations)
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setStyleSheet("""
            QProgressBar { 
                background-color: #313244; 
                border: none; 
                border-radius: 4px; 
                height: 4px; 
                text-align: center;
            }
            QProgressBar::chunk { background-color: #cba6f7; border-radius: 4px; }
        """)
        layout.addWidget(self.progress_bar)
        
        layout.addStretch()
        
        # Store references to update later
        card._status_indicator = self.status_indicator
        card._status_text = self.status_text
        card._stats_label = self.stats_label
        card._progress_bar = self.progress_bar
        
        return card
    
    def _make_system_card(self) -> QGroupBox:
        """Create system statistics card."""
        card = QGroupBox("💻 System Stats")
        card.setStyleSheet("""
            QGroupBox { 
                background-color: #1e1e2e; 
                border: 1px solid #45475a; 
                border-radius: 8px; 
                padding: 12px; 
                min-height: 140px;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #cba6f7; }
        """)
        
        layout = QVBoxLayout(card)
        
        self.db_size_label = QLabel("💾 Database: -- MB")
        self.db_size_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        layout.addWidget(self.db_size_label)
        
        self.total_size_label = QLabel("📦 Total Media: -- MB")
        self.total_size_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        layout.addWidget(self.total_size_label)
        
        self.image_count_label = QLabel("🖼️ Images: --")
        self.image_count_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        layout.addWidget(self.image_count_label)
        
        self.video_count_label = QLabel("🎬 Videos: --")
        self.video_count_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        layout.addWidget(self.video_count_label)
        
        self.queue_size_label = QLabel("📤 Queue: -- MB")
        self.queue_size_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        layout.addWidget(self.queue_size_label)
        
        layout.addStretch()
        
        # Store references
        card._db_size_label = self.db_size_label
        card._total_size_label = self.total_size_label
        card._image_count_label = self.image_count_label
        card._video_count_label = self.video_count_label
        card._queue_size_label = self.queue_size_label
        
        return card
    
    def _start_monitoring(self):
        """Start background status monitoring."""
        self.worker = DashboardWorker()
        self.worker.status_updated.connect(self._update_dashboard)
        self.worker.start()
    
    def _subscribe_to_events(self):
        """Subscribe to real-time events for activity log."""
        subscribe("archiver.post_processed", self._on_activity)
        subscribe("publisher.file_uploaded", self._on_activity)
        subscribe("scraper.image_scraped", self._on_activity)
        subscribe("archiver.download_start", self._on_activity)
        subscribe("publisher.upload_start", self._on_activity)
        subscribe("scraper.scrape_start", self._on_activity)
    
    def _on_activity(self, data):
        """Handle real-time activity events."""
        from datetime import datetime
        
        # Extract meaningful message based on event type
        if "post_id" in data:
            msg = f"📥 Post {data.get('post_id')}: {data.get('images', 0)} images, {data.get('videos', 0)} videos"
        elif "filename" in data:
            msg = f"📤 Uploaded {data.get('filename')}"
        elif "keyword" in data and "image_scraped" in str(data):
            msg = f"🔍 Scraped image for '{data.get('keyword')}'"
        elif "keyword" in data and "scrape_start" in str(data):
            msg = f"🔍 Starting scrape for '{data.get('keyword')}'"
        elif "blog" in data and "download_start" in str(data):
            msg = f"📥 Starting download from {data.get('blog')}"
        elif "blog" in data and "upload_start" in str(data):
            msg = f"📤 Starting upload to {data.get('blog')}"
        else:
            msg = f"Activity: {data}"
        
        # Add timestamp
        timestamp = datetime.now().strftime("%H:%M:%S")
        formatted_msg = f"[{timestamp}] {msg}"
        
        # Update activity log
        current = self.activity_log.text()
        if current == "No recent activity":
            new_log = formatted_msg
        else:
            lines = current.split("\n")
            if len(lines) > 8:
                lines = lines[:8]
            new_log = formatted_msg + "\n" + "\n".join(lines)
        
        self.activity_log.setText(new_log)
        
        # Trigger full refresh on major events
        QTimer.singleShot(500, self._refresh_full)
    
    def _update_dashboard(self, status: dict):
        """Update all dashboard components with latest status."""
        # Update header
        active_blog = status.get("active_profile", "--")
        if active_blog:
            self.active_profile_label.setText(f"Active Blog: {active_blog}")
        
        # Update Archiver card
        archiver = status.get("archiver", {})
        self._update_card(
            self.archiver_card,
            is_running=archiver.get("running", False),
            stats_label=f"📊 {archiver.get('posts_processed', 0)} posts\n"
                       f"🖼️ {archiver.get('images_downloaded', 0)} images\n"
                       f"🎬 {archiver.get('videos_downloaded', 0)} videos",
            extra_text=f" → {archiver.get('blog', 'No blog')}"
        )
        
        # Update Publisher card
        publisher = status.get("publisher", {})
        self._update_card(
            self.publisher_card,
            is_running=publisher.get("running", False),
            stats_label=f"📋 {publisher.get('queued', 0)} queued\n"
                       f"✅ {publisher.get('uploaded', 0)} uploaded",
            extra_text=f" → {publisher.get('blog', 'No blog')}"
        )
        
        # Update Scraper card
        scraper = status.get("scraper", {})
        current_kw = scraper.get('current_keyword', '')
        kw_text = f"\n🔍 '{current_kw}'" if current_kw and scraper.get("running") else ""
        self._update_card(
            self.scraper_card,
            is_running=scraper.get("running", False),
            stats_label=f"🖼️ {scraper.get('images_downloaded', 0)} scraped{kw_text}",
            extra_text=""
        )
        
        # Update System card
        system = status.get("system", {})
        self.system_card._db_size_label.setText(f"💾 Database: {system.get('database_size_mb', 0)} MB")
        self.system_card._total_size_label.setText(f"📦 Total Media: {system.get('total_size_mb', 0)} MB")
        self.system_card._image_count_label.setText(f"🖼️ Images: {system.get('total_images', 0):,}")
        self.system_card._video_count_label.setText(f"🎬 Videos: {system.get('total_videos', 0):,}")
        self.system_card._queue_size_label.setText(f"📤 Queue: {system.get('queue_folder_size_mb', 0)} MB")
        
        # Update global status indicator
        any_running = (archiver.get("running") or 
                      publisher.get("running") or 
                      scraper.get("running"))
        
        if any_running:
            self.global_status_label.setText("● Processing...")
            self.global_status_label.setStyleSheet("color: #f9e2af; font-size: 12px;")
        else:
            self.global_status_label.setText("● System Ready")
            self.global_status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")
    
    def _update_card(self, card, is_running: bool, stats_label: str, 
                     extra_text: str = "", progress: int = 0):
        """Update a module card's display."""
        if is_running:
            card._status_indicator.setText("🟢")
            card._status_indicator.setStyleSheet("font-size: 16px;")
            card._status_text.setText("Running")
            card._status_text.setStyleSheet("color: #a6e3a1; font-size: 12px;")
        else:
            card._status_indicator.setText("⚪")
            card._status_indicator.setStyleSheet("font-size: 16px;")
            card._status_text.setText("Idle")
            card._status_text.setStyleSheet("color: #6c7086; font-size: 12px;")
        
        display_stats = stats_label + extra_text
        card._stats_label.setText(display_stats)
    
    def _refresh_full(self):
        """Force a full status refresh."""
        if self.worker:
            self.worker.refresh_full()
    
    def _switch_to_tab(self, module_name: str):
        """Switch to a module's tab."""
        parent = self.window()
        if hasattr(parent, 'tabs'):
            for i in range(parent.tabs.count()):
                tab_text = parent.tabs.tabText(i).lower()
                if module_name.lower() in tab_text:
                    parent.tabs.setCurrentIndex(i)
                    break
    
    def closeEvent(self, event):
        """Clean up worker on close."""
        if self.worker:
            self.worker.stop()
            self.worker.wait(2000)
        event.accept()