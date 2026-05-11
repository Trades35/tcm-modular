# tcm-modular-beta/modules/dashboard/service.py
"""
Dashboard service - aggregates status from all modules via events.
"""

import threading
from datetime import datetime
from typing import Dict, Optional
from pathlib import Path

from core.config import get_config
from core.database import Database
from core.events import subscribe


class DashboardService:
    """Centralized status aggregator for all modules."""
    
    def __init__(self):
        self.cfg = get_config()
        self._lock = threading.Lock()
        
        # Cached statuses from each module
        self._archiver_status = {
            "running": False,
            "blog": "",
            "posts_processed": 0,
            "images_downloaded": 0,
            "videos_downloaded": 0,
            "last_post_id": None,
            "last_activity": None,
        }
        
        self._publisher_status = {
            "running": False,
            "blog": "",
            "queued": 0,
            "uploaded": 0,
            "last_upload": None,
        }
        
        self._scraper_status = {
            "running": False,
            "current_keyword": "",
            "images_downloaded": 0,
            "last_activity": None,
        }
        
        self._system_status = {
            "database_size_mb": 0,
            "queue_folder_size_mb": 0,
            "total_images": 0,
            "total_videos": 0,
            "config_valid": False,
        }
        
        # Subscribe to events
        self._subscribe_to_events()
    
    def _subscribe_to_events(self):
        """Subscribe to module events for real-time updates."""
        # Archiver events
        subscribe("archiver.download_start", self._on_archiver_start)
        subscribe("archiver.download_complete", self._on_archiver_complete)
        subscribe("archiver.post_processed", self._on_post_processed)
        
        # Publisher events
        subscribe("publisher.upload_start", self._on_publisher_start)
        subscribe("publisher.upload_complete", self._on_publisher_complete)
        subscribe("publisher.file_uploaded", self._on_file_uploaded)
        subscribe("publisher.scan_complete", self._on_scan_complete)
        
        # Scraper events
        subscribe("scraper.scrape_start", self._on_scraper_start)
        subscribe("scraper.scrape_complete", self._on_scraper_complete)
        subscribe("scraper.image_scraped", self._on_image_scraped)
        subscribe("scraper.all_complete", self._on_scraper_all_complete)
        
        # Settings events
        subscribe("settings.updated", self._on_settings_updated)
    
    # ── Event Handlers ─────────────────────────────────────────
    
    def _on_archiver_start(self, data):
        with self._lock:
            self._archiver_status["running"] = True
            self._archiver_status["blog"] = data.get("blog", "")
            self._archiver_status["last_activity"] = datetime.now()
            # Reset counters for new run
            self._archiver_status["posts_processed"] = 0
            self._archiver_status["images_downloaded"] = 0
            self._archiver_status["videos_downloaded"] = 0
    
    def _on_archiver_complete(self, data):
        with self._lock:
            self._archiver_status["running"] = False
            self._archiver_status["last_activity"] = datetime.now()
    
    def _on_post_processed(self, data):
        with self._lock:
            self._archiver_status["posts_processed"] += 1
            self._archiver_status["images_downloaded"] += data.get("images", 0)
            self._archiver_status["videos_downloaded"] += data.get("videos", 0)
            self._archiver_status["last_post_id"] = data.get("post_id")
            self._archiver_status["last_activity"] = datetime.now()
    
    def _on_publisher_start(self, data):
        with self._lock:
            self._publisher_status["running"] = True
            self._publisher_status["blog"] = data.get("blog", "")
    
    def _on_publisher_complete(self, data):
        with self._lock:
            self._publisher_status["running"] = False
            self._publisher_status["last_upload"] = datetime.now()
            self._publisher_status["uploaded"] = data.get("success", 0)
    
    def _on_file_uploaded(self, data):
        with self._lock:
            self._publisher_status["uploaded"] += 1
    
    def _on_scan_complete(self, data):
        with self._lock:
            self._publisher_status["queued"] = data.get("files_found", 0)
            self._refresh_queue_size()
    
    def _on_scraper_start(self, data):
        with self._lock:
            self._scraper_status["running"] = True
            self._scraper_status["current_keyword"] = data.get("keyword", "")
    
    def _on_scraper_complete(self, data):
        with self._lock:
            self._scraper_status["images_downloaded"] = data.get("images_downloaded", 0)
    
    def _on_scraper_all_complete(self, data):
        with self._lock:
            self._scraper_status["running"] = False
            self._scraper_status["last_activity"] = datetime.now()
            self._scraper_status["images_downloaded"] = data.get("total_images", 0)
    
    def _on_image_scraped(self, data):
        with self._lock:
            self._scraper_status["images_downloaded"] += 1
    
    def _on_settings_updated(self, data):
        with self._lock:
            self._system_status["config_valid"] = data.get("has_tumblr_keys", False)
            self._refresh_system_stats()
    
    # ── Status Getters ─────────────────────────────────────────
    
    def _refresh_system_stats(self):
        """Refresh disk and database statistics."""
        try:
            # Get database stats from active profile
            output_dir = self.cfg.get_active_output_dir()
            db_path = Path(output_dir) / "downloads.db"
            if db_path.exists():
                self._system_status["database_size_mb"] = round(db_path.stat().st_size / (1024 * 1024), 1)
                
                # Get counts from database
                db = Database(db_path)
                status = db.get_status()
                self._system_status["total_images"] = status.get("total_images", 0)
                self._system_status["total_videos"] = status.get("total_videos", 0)
                self._system_status["total_size_mb"] = round(
                    (status.get("img_bytes", 0) + status.get("vid_bytes", 0)) / (1024 * 1024), 1
                )
                db.close()
            
            self._refresh_queue_size()
            
        except Exception as e:
            pass
    
    def _refresh_queue_size(self):
        """Refresh queue folder statistics."""
        try:
            queue_dir = Path(self.cfg.queue_dir)
            if queue_dir.exists():
                total_size = sum(f.stat().st_size for f in queue_dir.rglob("*") if f.is_file())
                self._system_status["queue_folder_size_mb"] = round(total_size / (1024 * 1024), 1)
        except Exception:
            pass
    
    def get_full_status(self) -> Dict:
        """Get complete dashboard status."""
        with self._lock:
            self._refresh_system_stats()
            return {
                "archiver": self._archiver_status.copy(),
                "publisher": self._publisher_status.copy(),
                "scraper": self._scraper_status.copy(),
                "system": self._system_status.copy(),
                "active_profile": self.cfg.get_active_blog_name(),
                "active_output": self.cfg.get_active_output_dir(),
                "timestamp": datetime.now().isoformat(),
            }
    
    def get_quick_status(self) -> Dict:
        """Get lightweight status for UI polling."""
        with self._lock:
            return {
                "archiver_running": self._archiver_status["running"],
                "publisher_running": self._publisher_status["running"],
                "scraper_running": self._scraper_status["running"],
                "queued_count": self._publisher_status["queued"],
                "active_blog": self.cfg.get_active_blog_name(),
                "active_profile": self.cfg.get_active_blog_name(),
            }