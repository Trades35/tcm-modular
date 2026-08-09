"""
QThread worker for the Archiver module.
Runs download operations off the main GUI thread.
"""

import logging

from PySide6.QtCore import QThread, Signal

from .service import ArchiverService

logger = logging.getLogger(__name__)


class ArchiverWorker(QThread):
    """Background worker for fetching posts and downloading media."""

    # Signals
    log_message = Signal(str, str)
    stats_updated = Signal(dict)
    progress_range = Signal(int, int)
    post_progress = Signal(int, int)
    download_complete = Signal()
    error_occurred = Signal(str)

    def __init__(
        self,
        blog_name: str,
        output_dir: str,
        limit: int = 1000,
        content_type: str = "all",
        batch_size: int = 20,
        parallel_count: int = 4,
        skip_reblogs: bool = False,
        tags: str = None,
        date_filter: dict = None,
        parent=None,
    ):
        super().__init__(parent)
        self.blog_name = blog_name
        self.output_dir = output_dir
        self.limit = limit
        self.content_type = content_type
        self.batch_size = batch_size
        self.parallel_count = parallel_count
        self.skip_reblogs = skip_reblogs
        self.tags = tags
        self.date_filter = date_filter or {}
        self._stop_requested = False

    def run(self):
        """Main worker entry point."""
        try:
            service = ArchiverService(
                blog_name=self.blog_name,
                output_dir=self.output_dir,
            )

            if not service.is_ready:
                self.log_message.emit(
                    "ERROR", "Tumblr API keys not configured. Please set them in Settings."
                )
                service.close()
                self.download_complete.emit()
                return

            service.reset_counters()
            service._log_callback = lambda level, msg: self.log_message.emit(level, msg)

            # ── Debug monitoring (optional, won't crash if module missing) ──
            try:
                from modules.debug.service import get_debug_service
                debug = get_debug_service()
                service._debug_monitor_batch = debug.monitor_batch
                service._debug_monitor_post = debug.monitor_post
                self.log_message.emit("INFO", "🐛 Debug monitoring active")
            except ImportError:
                self.log_message.emit("INFO", "Debug module not installed — monitoring skipped")
            except Exception as e:
                self.log_message.emit("WARNING", f"Debug init failed: {e}")

            # Fetch posts
            posts = service.fetch_posts(
                limit=self.limit,
                content_type=self.content_type,
                batch_size=self.batch_size,
                progress_callback=lambda cur, tot: self.progress_range.emit(cur, tot),
                stop_flag=lambda: self._stop_requested,
            )

            if self._stop_requested:
                self.log_message.emit("INFO", "Download stopped by user.")
                service.close()
                self.download_complete.emit()
                return

            if not posts:
                self.log_message.emit("INFO", "No new posts to process.")
                service.close()
                self.download_complete.emit()
                return

            # ── Apply filters ──────────────────────────────────
            original_count = len(posts)

            # Filter: skip reblogs
            if self.skip_reblogs:
                posts = [p for p in posts if not p.get("reblogged_from_id")]
                skipped = original_count - len(posts)
                if skipped:
                    self.log_message.emit(
                        "INFO", f"⏭ Skipped {skipped} reblogged post(s)"
                    )
                    original_count = len(posts)

            # Filter: date range
            if self.date_filter.get("from") or self.date_filter.get("to"):
                from datetime import datetime
                filtered = []
                for p in posts:
                    timestamp = p.get("timestamp")
                    if not timestamp:
                        filtered.append(p)
                        continue
                    post_date = datetime.fromtimestamp(timestamp)
                    if self.date_filter.get("from") and post_date.date() < self.date_filter["from"]:
                        continue
                    if self.date_filter.get("to") and post_date.date() > self.date_filter["to"]:
                        continue
                    filtered.append(p)
                skipped = original_count - len(filtered)
                if skipped:
                    self.log_message.emit(
                        "INFO", f"⏭ Skipped {skipped} post(s) outside date range"
                    )
                posts = filtered
                original_count = len(posts)

            # Filter: tags
            if self.tags:
                tag_list = [t.strip().lower() for t in self.tags.split(",") if t.strip()]
                if tag_list:
                    filtered = []
                    for p in posts:
                        post_tags = [t.lower() for t in p.get("tags", [])]
                        if any(tag in post_tags for tag in tag_list):
                            filtered.append(p)
                    skipped = original_count - len(filtered)
                    if skipped:
                        self.log_message.emit(
                            "INFO", f"⏭ Skipped {skipped} post(s) not matching tags: {', '.join(tag_list)}"
                        )
                    posts = filtered

            if not posts:
                self.log_message.emit("INFO", "No posts remaining after filters.")
                service.close()
                self.download_complete.emit()
                return

            # ── Process posts ──────────────────────────────────
            total = len(posts)
            self.post_progress.emit(0, total)

            for i, post in enumerate(posts):
                if self._stop_requested:
                    self.log_message.emit("INFO", "Download stopped by user.")
                    break

                post_id = str(post.get("id", f"unknown_{i}"))
                post_type = post.get("type", "unknown")
                self.log_message.emit(
                    "INFO", f"[{i + 1}/{total}] Post {post_id} (type: {post_type})"
                )

                service.process_post(post, post_id, parallel_count=self.parallel_count, stop_flag=lambda: self._stop_requested)
                self.post_progress.emit(i + 1, total)
                self.stats_updated.emit(service.get_stats())

            service.close()
            self.log_message.emit("INFO", "Download complete.")
            self.stats_updated.emit(service.get_stats())
            self.download_complete.emit()

        except Exception as e:
            logger.exception("Fatal error in archiver worker")
            self.error_occurred.emit(str(e))

    def stop(self):
        """Request graceful stop after current post completes."""
        self._stop_requested = True