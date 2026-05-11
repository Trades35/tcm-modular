# tcm-modular-beta/modules/dashboard/worker.py
"""Background worker for dashboard status updates."""

from PySide6.QtCore import QThread, Signal
from .service import DashboardService


class DashboardWorker(QThread):
    """Periodically polls for status updates without blocking UI."""
    
    status_updated = Signal(dict)
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.service = DashboardService()
        self._running = True
    
    def run(self):
        """Run periodic status updates."""
        import time
        
        # Send initial full status
        self.status_updated.emit(self.service.get_full_status())
        
        # Poll every 2 seconds for quick updates
        poll_count = 0
        while self._running:
            time.sleep(2)
            if self._running:
                # Every 30 seconds (15 polls), send full status
                poll_count += 1
                if poll_count >= 15:
                    poll_count = 0
                    self.status_updated.emit(self.service.get_full_status())
                else:
                    self.status_updated.emit(self.service.get_quick_status())
    
    def stop(self):
        self._running = False
    
    def refresh_full(self):
        """Manually trigger a full status refresh."""
        self.status_updated.emit(self.service.get_full_status())