"""
Background worker for dashboard status updates.
"""

import time
from PySide6.QtCore import QThread, Signal
from .service import DashboardService


class DashboardWorker(QThread):
    """Periodically polls for status updates."""
    
    status_updated = Signal(dict)
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.service = DashboardService()
        self._running = True
    
    def run(self):
        """Run periodic status updates."""
        while self._running:
            self.status_updated.emit(self.service.get_status())
            time.sleep(2)  # Update every 2 seconds
    
    def stop(self):
        self._running = False