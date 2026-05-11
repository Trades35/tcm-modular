"""
Dashboard service - reads data from databases and tracks running state.
"""

import threading
from datetime import datetime
from typing import Dict
from pathlib import Path

from core.config import get_config
from core.database import Database
from core.events import subscribe


class DashboardService:
    """Centralized status aggregator for all modules."""
    
    def __init__(self):
        self.cfg = get_config()
        self._lock = threading.Lock()
        
        # Simple running flags (event-based)
        self._archiver_running = False
        self._publisher_running = False
        self._scraper_running = False
        
        # Subscribe to events
        self._subscribe_to_events()
    
    def _subscribe_to_events(self):
        """Subscribe to module events for running state."""
        subscribe("archiver.download_start", lambda d: self._set_archiver_running(True))
        subscribe("archiver.download_complete", lambda d: self._set_archiver_running(False))
        subscribe("publisher.upload_start", lambda d: self._set_publisher_running(True))
        subscribe("publisher.upload_complete", lambda d: self._set_publisher_running(False))
        subscribe("scraper.scrape_start", lambda d: self._set_scraper_running(True))
        subscribe("scraper.all_complete", lambda d: self._set_scraper_running(False))
    
    def _set_archiver_running(self, running: bool):
        with self._lock:
            self._archiver_running = running
    
    def _set_publisher_running(self, running: bool):
        with self._lock:
            self._publisher_running = running
    
    def _set_scraper_running(self, running: bool):
        with self._lock:
            self._scraper_running = running
    
    def get_status(self) -> Dict:
        """Get current dashboard status."""
        with self._lock:
            return {
                "archiver_running": self._archiver_running,
                "publisher_running": self._publisher_running,
                "scraper_running": self._scraper_running,
                "active_blog": self.cfg.get_active_blog_name(),
                "timestamp": datetime.now().isoformat(),
            }