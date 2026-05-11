"""
Dashboard UI - central command center showing all module status.
"""

import os
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.config import get_config
from core.database import Database
from .worker import DashboardWorker


class DashboardWidget(QWidget):
    """Central dashboard showing status of all modules."""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self.worker = None
        self._setup_ui()
        self._start_monitoring()
    
    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        
        # Scroll area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background-color: transparent; }")
        
        container = QWidget()
        container_layout = QVBoxLayout(container)
        container_layout.setSpacing(12)
        
        # Header
        header = self._make_header()
        container_layout.addWidget(header)
        
        # Stats Cards (2x2 grid)
        cards_grid = QGridLayout()
        cards_grid.setSpacing(12)
        
        self.archiver_card = self._make_archiver_card()
        cards_grid.addWidget(self.archiver_card, 0, 0)
        
        self.publisher_card = self._make_publisher_card()
        cards_grid.addWidget(self.publisher_card, 0, 1)
        
        self.scraper_card = self._make_scraper_card()
        cards_grid.addWidget(self.scraper_card, 1, 0)
        
        self.system_card = self._make_system_card()
        cards_grid.addWidget(self.system_card, 1, 1)
        
        container_layout.addLayout(cards_grid)
        
        # Quick Actions
        actions_group = QGroupBox("Quick Actions")
        actions_group.setStyleSheet("""
            QGroupBox { 
                border: 1px solid #45475a; 
                border-radius: 8px; 
                margin-top: 8px; 
                padding-top: 16px; 
            }
            QGroupBox::title { 
                subcontrol-origin: margin; 
                left: 12px; 
                padding: 0 6px; 
                color: #cba6f7; 
            }
        """)
        actions_layout = QHBoxLayout(actions_group)
        
        self.archiver_btn = QPushButton("📥 Go to Archiver")
        self.archiver_btn.clicked.connect(lambda: self._switch_tab(1))
        actions_layout.addWidget(self.archiver_btn)
        
        self.publisher_btn = QPushButton("📤 Go to Publisher")
        self.publisher_btn.clicked.connect(lambda: self._switch_tab(2))
        actions_layout.addWidget(self.publisher_btn)
        
        self.scraper_btn = QPushButton("🔍 Go to Scraper")
        self.scraper_btn.clicked.connect(lambda: self._switch_tab(3))
        actions_layout.addWidget(self.scraper_btn)
        
        self.refresh_btn = QPushButton("🔄 Refresh Stats")
        self.refresh_btn.clicked.connect(self._refresh_stats)
        actions_layout.addWidget(self.refresh_btn)
        
        actions_layout.addStretch()
        container_layout.addWidget(actions_group)
        
        scroll.setWidget(container)
        layout.addWidget(scroll)
        
        # Initial stats refresh
        QTimer.singleShot(500, self._refresh_stats)
    
    def _make_header(self) -> QWidget:
        """Create header widget."""
        header = QWidget()
        header.setStyleSheet("""
            QWidget { 
                background-color: #181825; 
                border-radius: 8px; 
                padding: 8px; 
            }
        """)
        layout = QHBoxLayout(header)
        
        self.title_label = QLabel("📊 TCM Modular Dashboard")
        self.title_label.setStyleSheet("font-size: 16px; font-weight: bold; color: #cba6f7;")
        layout.addWidget(self.title_label)
        
        layout.addStretch()
        
        self.status_label = QLabel("● System Ready")
        self.status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")
        layout.addWidget(self.status_label)
        
        return header
    
    def _make_archiver_card(self) -> QGroupBox:
        """Create Archiver status card."""
        card = QGroupBox("📥 Archiver")
        card.setStyleSheet("""
            QGroupBox { 
                background-color: #1e1e2e; 
                border: 1px solid #45475a; 
                border-radius: 8px; 
                padding: 12px; 
                min-height: 150px;
            }
            QGroupBox::title { 
                subcontrol-origin: margin; 
                left: 12px; 
                padding: 0 6px; 
                color: #cba6f7; 
            }
        """)
        
        layout = QVBoxLayout(card)
        
        # Status indicator
        status_layout = QHBoxLayout()
        self.archiver_indicator = QLabel("⚪")
        self.archiver_indicator.setStyleSheet("font-size: 14px;")
        status_layout.addWidget(self.archiver_indicator)
        
        self.archiver_status_text = QLabel("Idle")
        self.archiver_status_text.setStyleSheet("color: #6c7086; font-size: 11px;")
        status_layout.addWidget(self.archiver_status_text)
        status_layout.addStretch()
        layout.addLayout(status_layout)
        
        # Stats
        self.archiver_stats = QLabel("Loading...")
        self.archiver_stats.setStyleSheet("color: #cdd6f4; font-size: 12px;")
        self.archiver_stats.setWordWrap(True)
        layout.addWidget(self.archiver_stats)
        
        layout.addStretch()
        
        return card
    
    def _make_publisher_card(self) -> QGroupBox:
        """Create Publisher status card."""
        card = QGroupBox("📤 Publisher")
        card.setStyleSheet("""
            QGroupBox { 
                background-color: #1e1e2e; 
                border: 1px solid #45475a; 
                border-radius: 8px; 
                padding: 12px; 
                min-height: 150px;
            }
            QGroupBox::title { 
                subcontrol-origin: margin; 
                left: 12px; 
                padding: 0 6px; 
                color: #cba6f7; 
            }
        """)
        
        layout = QVBoxLayout(card)
        
        # Status indicator
        status_layout = QHBoxLayout()
        self.publisher_indicator = QLabel("⚪")
        self.publisher_indicator.setStyleSheet("font-size: 14px;")
        status_layout.addWidget(self.publisher_indicator)
        
        self.publisher_status_text = QLabel("Idle")
        self.publisher_status_text.setStyleSheet("color: #6c7086; font-size: 11px;")
        status_layout.addWidget(self.publisher_status_text)
        status_layout.addStretch()
        layout.addLayout(status_layout)
        
        # Stats
        self.publisher_stats = QLabel("Loading...")
        self.publisher_stats.setStyleSheet("color: #cdd6f4; font-size: 12px;")
        self.publisher_stats.setWordWrap(True)
        layout.addWidget(self.publisher_stats)
        
        layout.addStretch()
        
        return card
    
    def _make_scraper_card(self) -> QGroupBox:
        """Create Scraper status card."""
        card = QGroupBox("🔍 Scraper")
        card.setStyleSheet("""
            QGroupBox { 
                background-color: #1e1e2e; 
                border: 1px solid #45475a; 
                border-radius: 8px; 
                padding: 12px; 
                min-height: 150px;
            }
            QGroupBox::title { 
                subcontrol-origin: margin; 
                left: 12px; 
                padding: 0 6px; 
                color: #cba6f7; 
            }
        """)
        
        layout = QVBoxLayout(card)
        
        # Status indicator
        status_layout = QHBoxLayout()
        self.scraper_indicator = QLabel("⚪")
        self.scraper_indicator.setStyleSheet("font-size: 14px;")
        status_layout.addWidget(self.scraper_indicator)
        
        self.scraper_status_text = QLabel("Idle")
        self.scraper_status_text.setStyleSheet("color: #6c7086; font-size: 11px;")
        status_layout.addWidget(self.scraper_status_text)
        status_layout.addStretch()
        layout.addLayout(status_layout)
        
        # Stats
        self.scraper_stats = QLabel("Loading...")
        self.scraper_stats.setStyleSheet("color: #cdd6f4; font-size: 12px;")
        self.scraper_stats.setWordWrap(True)
        layout.addWidget(self.scraper_stats)
        
        layout.addStretch()
        
        return card
    
    def _make_system_card(self) -> QGroupBox:
        """Create System stats card."""
        card = QGroupBox("💻 System")
        card.setStyleSheet("""
            QGroupBox { 
                background-color: #1e1e2e; 
                border: 1px solid #45475a; 
                border-radius: 8px; 
                padding: 12px; 
                min-height: 150px;
            }
            QGroupBox::title { 
                subcontrol-origin: margin; 
                left: 12px; 
                padding: 0 6px; 
                color: #cba6f7; 
            }
        """)
        
        layout = QVBoxLayout(card)
        
        self.system_stats = QLabel("Loading...")
        self.system_stats.setStyleSheet("color: #cdd6f4; font-size: 12px;")
        self.system_stats.setWordWrap(True)
        layout.addWidget(self.system_stats)
        
        layout.addStretch()
        
        return card
    
    def _start_monitoring(self):
        """Start background monitoring for running state."""
        self.worker = DashboardWorker()
        self.worker.status_updated.connect(self._update_running_status)
        self.worker.start()
    
    def _update_running_status(self, status: dict):
        """Update only the running status indicators."""
        # Archiver
        if status.get("archiver_running"):
            self.archiver_indicator.setText("🟢")
            self.archiver_status_text.setText("Running")
            self.archiver_status_text.setStyleSheet("color: #a6e3a1; font-size: 11px;")
        else:
            self.archiver_indicator.setText("⚪")
            self.archiver_status_text.setText("Idle")
            self.archiver_status_text.setStyleSheet("color: #6c7086; font-size: 11px;")
        
        # Publisher
        if status.get("publisher_running"):
            self.publisher_indicator.setText("🟢")
            self.publisher_status_text.setText("Running")
            self.publisher_status_text.setStyleSheet("color: #a6e3a1; font-size: 11px;")
        else:
            self.publisher_indicator.setText("⚪")
            self.publisher_status_text.setText("Idle")
            self.publisher_status_text.setStyleSheet("color: #6c7086; font-size: 11px;")
        
        # Scraper
        if status.get("scraper_running"):
            self.scraper_indicator.setText("🟢")
            self.scraper_status_text.setText("Running")
            self.scraper_status_text.setStyleSheet("color: #a6e3a1; font-size: 11px;")
        else:
            self.scraper_indicator.setText("⚪")
            self.scraper_status_text.setText("Idle")
            self.scraper_status_text.setStyleSheet("color: #6c7086; font-size: 11px;")
        
        # Global status
        any_running = (status.get("archiver_running") or 
                      status.get("publisher_running") or 
                      status.get("scraper_running"))
        
        if any_running:
            self.status_label.setText("● Processing...")
            self.status_label.setStyleSheet("color: #f9e2af; font-size: 12px;")
        else:
            self.status_label.setText("● System Ready")
            self.status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")
    
    def _refresh_stats(self):
        """Manually refresh all static stats from databases."""
        # Refresh Archiver stats
        self._refresh_archiver_stats()
        
        # Refresh Publisher stats
        self._refresh_publisher_stats()
        
        # Refresh Scraper stats
        self._refresh_scraper_stats()
        
        # Refresh System stats
        self._refresh_system_stats()
    
    def _refresh_archiver_stats(self):
        """Get Archiver stats from database."""
        try:
            output_dir = self.cfg.get_active_output_dir()
            db_path = Path(output_dir) / "downloads.db"
            
            if db_path.exists():
                db = Database(db_path)
                status = db.get_status()
                
                total_images = status.get("total_images", 0)
                total_videos = status.get("total_videos", 0)
                posts = status.get("total_processed", 0)
                db_size = db_path.stat().st_size / (1024 * 1024)
                
                self.archiver_stats.setText(
                    f"📄 Posts: {posts:,}\n"
                    f"🖼️ Images: {total_images:,}\n"
                    f"🎬 Videos: {total_videos:,}\n"
                    f"💾 Database: {db_size:.1f} MB"
                )
                db.close()
            else:
                self.archiver_stats.setText("No database yet\nRun a download first")
        except Exception as e:
            self.archiver_stats.setText(f"Error: {str(e)[:50]}")
    
    def _refresh_publisher_stats(self):
        """Get Publisher stats from queue folder and database."""
        try:
            # Count queued files
            queue_dir = Path(self.cfg.queue_dir)
            queued = 0
            if queue_dir.exists():
                image_extensions = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
                queued = sum(1 for f in queue_dir.iterdir() 
                           if f.is_file() and f.suffix.lower() in image_extensions)
            
            # Get uploaded count
            uploaded = 0
            publisher_db = Path(self.cfg.queue_dir).parent / "publisher.db"
            if publisher_db.exists():
                db = Database(publisher_db)
                conn = db.conn
                cursor = conn.cursor()
                cursor.execute("SELECT COUNT(*) FROM uploads WHERE status='uploaded'")
                row = cursor.fetchone()
                if row:
                    uploaded = row[0]
                db.close()
            
            self.publisher_stats.setText(
                f"📋 Queued: {queued}\n"
                f"✅ Uploaded: {uploaded}\n"
                f"📁 Queue: {self.cfg.queue_dir}"
            )
        except Exception as e:
            self.publisher_stats.setText(f"Error: {str(e)[:50]}")
    
    def _refresh_scraper_stats(self):
        """Get Scraper stats from database."""
        try:
            # Try to find scraper database
            scraper_db_paths = [
                Path("downloads") / "scraper.db",
                Path.home() / "Downloads" / "scraper.db",
            ]
            
            total_images = 0
            db_size = 0
            
            for db_path in scraper_db_paths:
                if db_path.exists():
                    db_size = db_path.stat().st_size / (1024 * 1024)
                    db = Database(db_path)
                    conn = db.conn
                    cursor = conn.cursor()
                    cursor.execute("SELECT COUNT(*) FROM scraped_images")
                    row = cursor.fetchone()
                    if row:
                        total_images = row[0]
                    db.close()
                    break
            
            if total_images > 0:
                self.scraper_stats.setText(
                    f"🖼️ Images scraped: {total_images:,}\n"
                    f"💾 Database: {db_size:.1f} MB"
                )
            else:
                self.scraper_stats.setText("No scraper data yet\nRun a scrape first")
        except Exception as e:
            self.scraper_stats.setText(f"Error: {str(e)[:50]}")
    
    def _refresh_system_stats(self):
        """Get System stats."""
        try:
            # Get total disk usage
            output_dir = self.cfg.get_active_output_dir()
            db_path = Path(output_dir) / "downloads.db"
            
            total_db_size = 0
            if db_path.exists():
                total_db_size += db_path.stat().st_size / (1024 * 1024)
            
            # Check API status
            api_status = "✓ Configured" if self.cfg.has_tumblr_keys else "✗ Missing"
            api_color = "#a6e3a1" if self.cfg.has_tumblr_keys else "#f38ba8"
            
            # Get active profile
            active_blog = self.cfg.get_active_blog_name() or "None"
            
            self.system_stats.setText(
                f"💾 Total DB Size: {total_db_size:.1f} MB\n"
                f"🔑 API Keys: <span style='color:{api_color}'>{api_status}</span>\n"
                f"📡 Active Blog: {active_blog}\n"
                f"📁 Output: {output_dir}"
            )
            self.system_stats.setTextFormat(Qt.RichText)
        except Exception as e:
            self.system_stats.setText(f"Error: {str(e)[:50]}")
    
    def _switch_tab(self, index: int):
        """Switch to a different tab."""
        main_window = self.window()
        if hasattr(main_window, 'tabs'):
            if index < main_window.tabs.count():
                main_window.tabs.setCurrentIndex(index)
    
    def closeEvent(self, event):
        """Clean up on close."""
        if self.worker:
            self.worker.stop()
            self.worker.wait(2000)
        event.accept()