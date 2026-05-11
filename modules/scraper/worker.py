# tcm-modular-beta/modules/scraper/worker.py
"""QThread worker for the Scraper module with event emissions."""

import logging

from PySide6.QtCore import QThread, Signal

from .service import ScraperService
from core.events import emit

logger = logging.getLogger(__name__)


class ScraperWorker(QThread):
    """Runs scraper operations off the GUI thread."""

    log_message = Signal(str, str)
    progress_update = Signal(int, int)
    scrape_complete = Signal(int)
    error_occurred = Signal(str)

    def __init__(
        self,
        download_dir: str,
        keywords: list,
        subreddits: list,
        images_per_sort: int = 25,
        google_per_keyword: int = 25,
        use_reddit_subreddits: bool = True,
        use_reddit_search: bool = True,
        use_google: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self.download_dir = download_dir
        self.keywords = keywords
        self.subreddits = subreddits
        self.images_per_sort = images_per_sort
        self.google_per_keyword = google_per_keyword
        self.use_reddit_subreddits = use_reddit_subreddits
        self.use_reddit_search = use_reddit_search
        self.use_google = use_google
        self._stop_requested = False

    def run(self):
        try:
            from pathlib import Path
            from core.database import Database

            db = Database(Path(self.download_dir) / "scraper.db")
            db.init_tables()

            service = ScraperService(download_dir=self.download_dir, db=db)

            # Intercept logger to emit signals
            self._hook_logger(service)

            total_images = 0
            
            # Process each keyword and emit events
            for keyword in self.keywords:
                if self._stop_requested:
                    break
                    
                # Emit scrape start for this keyword
                emit("scraper.scrape_start", {
                    "keyword": keyword,
                    "download_dir": self.download_dir,
                    "sources": {
                        "subreddits": self.use_reddit_subreddits,
                        "search": self.use_reddit_search,
                        "google": self.use_google,
                    }
                })
                
                # Run the scraper for this keyword
                total = service.run_all(
                    keywords=[keyword],  # Process one keyword at a time for events
                    subreddits=self.subreddits if self.use_reddit_subreddits else [],
                    images_per_sort=self.images_per_sort,
                    google_per_keyword=self.google_per_keyword,
                    use_reddit_subreddits=self.use_reddit_subreddits,
                    use_reddit_search=self.use_reddit_search,
                    use_google=self.use_google,
                )
                
                total_images += total
                
                # Emit scrape complete for this keyword
                emit("scraper.scrape_complete", {
                    "keyword": keyword,
                    "images_downloaded": total,
                    "total_so_far": total_images,
                })
                
                # Emit individual image scraped events (from the service)
                # This is handled by modifying the service's download method
                # See note below

            service.close()
            db.close()
            
            # Emit final complete event
            emit("scraper.all_complete", {
                "keywords": self.keywords,
                "total_images": total_images,
                "download_dir": self.download_dir,
            })
            
            self.scrape_complete.emit(total_images)

        except Exception as e:
            logger.exception("Fatal error in scraper worker")
            emit("scraper.error", {"error": str(e)})
            self.error_occurred.emit(str(e))

    def _hook_logger(self, service):
        """Redirect service's logger calls to signals for the UI."""
        import logging

        class SignalHandler(logging.Handler):
            def __init__(self, signal):
                super().__init__()
                self.signal = signal

            def emit(self, record):
                self.signal.emit(record.levelname, record.getMessage())

        handler = SignalHandler(self.log_message)
        handler.setLevel(logging.INFO)
        logger = logging.getLogger("modules.scraper.service")
        logger.addHandler(handler)
        self._logger_handler = handler
        
        # Also patch the download method to emit events
        self._patch_download_method(service)
    
    def _patch_download_method(self, service):
        """Patch the download method to emit events for each image."""
        original_download = service._download_image
        
        def patched_download(url, keyword, source, index):
            result = original_download(url, keyword, source, index)
            if result:
                emit("scraper.image_scraped", {
                    "keyword": keyword,
                    "source": source,
                    "url": url,
                    "filename": f"{keyword}_{source}_{index}.jpg",
                })
            return result
        
        service._download_image = patched_download

    def stop(self):
        self._stop_requested = True