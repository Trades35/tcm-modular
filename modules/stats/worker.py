# tcm-modular-beta/modules/stats/worker.py
"""QThread worker for stats analysis."""

from PySide6.QtCore import QThread, Signal
from .service import StatsService
from core.events import emit


class StatsWorker(QThread):
    """Runs stats analysis off the GUI thread."""
    
    stats_ready = Signal(dict)
    error_occurred = Signal(str)
    
    def __init__(self, blog_name: str, num_posts: int = 50, parent=None):
        super().__init__(parent)
        self.blog_name = blog_name
        self.num_posts = num_posts
    
    def run(self):
        try:
            emit("stats.analysis_start", {"blog": self.blog_name, "num_posts": self.num_posts})
            
            service = StatsService(self.blog_name)
            result = service.analyze_posts(self.num_posts)
            
            emit("stats.analysis_complete", {
                "blog": self.blog_name,
                "total_posts": result.get("total_analyzed", 0),
                "has_gaps": bool(result.get("gaps")),
            })
            
            self.stats_ready.emit(result)
        except Exception as e:
            emit("stats.analysis_error", {"blog": self.blog_name, "error": str(e)})
            self.error_occurred.emit(str(e))