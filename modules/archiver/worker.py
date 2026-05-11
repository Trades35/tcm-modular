# tcm-modular-beta/modules/archiver/worker.py
"""QThread worker for the Archiver module with event emissions."""

import logging

from PySide6.QtCore import QThread, Signal

from .service import ArchiverService
from core.config import get_config
from core.events import emit

logger = logging.getLogger(__name__)


class ArchiverWorker(QThread):
    """Runs archiver downloads off the GUI thread."""

    log_message = Signal(str, str)
    stats_updated = Signal(dict)
    progress_range = Signal(int, int)
    post_progress = Signal(int, int)
    download_complete = Signal()
    first_new_post_id = Signal(str)
    file_downloaded = Signal(dict)
    error_occurred = Signal(str)

    def __init__(self, blog_name: str, output_dir: str, parent=None):
        super().__init__(parent)
        self.blog_name = blog_name
        self.output_dir = output_dir
        self._stop_requested = False

    def run(self):
        try:
            # Emit start event
            emit("archiver.download_start", {"blog": self.blog_name, "output_dir": self.output_dir})
            
            cfg = get_config()
            service = ArchiverService(blog_name=self.blog_name, output_dir=self.output_dir)

            if not service.is_ready:
                self.error_occurred.emit("Tumblr API keys not configured. Please set them in Settings.")
                service.close()
                emit("archiver.download_complete", {"blog": self.blog_name, "success": False, "error": "API keys missing"})
                return

            service.reset_counters()

            posts = service.fetch_posts(
                limit=cfg.download_limit,
                content_type=cfg.content_type,
                batch_size=cfg.batch_size,
                progress_callback=lambda cur, tot: self.progress_range.emit(cur, tot),
                stop_flag=lambda: self._stop_requested,
                stop_after_post_id=cfg.get_last_seen_post_id(),
            )

            if self._stop_requested or not posts:
                service.close()
                emit("archiver.download_complete", {"blog": self.blog_name, "success": False, "stopped": True})
                self.download_complete.emit()
                return

            total = len(posts)
            self.post_progress.emit(0, total)
            
            images_total = 0
            videos_total = 0

            for i, post in enumerate(posts):
                if self._stop_requested:
                    break

                post_id = str(post.get("id", f"unknown_{i}"))
                if i == 0:
                    self.first_new_post_id.emit(post_id)

                self.log_message.emit("INFO", f"[{i + 1}/{total}] Post {post_id} (type: {post.get('type', 'unknown')})")

                img_dl, vid_dl = service.process_post(
                    post, post_id,
                    parallel_count=cfg.parallel_count,
                    stop_flag=lambda: self._stop_requested,
                )
                
                images_total += img_dl
                videos_total += vid_dl

                stats = service.get_stats()
                self.stats_updated.emit(stats)
                self.post_progress.emit(i + 1, total)

                # Emit post processed event
                emit("archiver.post_processed", {
                    "post_id": post_id,
                    "images": img_dl,
                    "videos": vid_dl,
                    "text": 1 if stats.get("text_saved", 0) else 0,
                    "blog": self.blog_name,
                })

                # Update last_seen_post_id
                cfg.set_last_seen_post_id(post_id)
                cfg.save()

            service.close()
            
            # Emit completion event
            emit("archiver.download_complete", {
                "blog": self.blog_name,
                "success": True,
                "posts": total,
                "images": images_total,
                "videos": videos_total,
            })
            
            self.download_complete.emit()

        except Exception as e:
            logger.exception("Fatal error in archiver worker")
            emit("archiver.download_complete", {"blog": self.blog_name, "success": False, "error": str(e)})
            self.error_occurred.emit(str(e))

    def stop(self):
        self._stop_requested = True