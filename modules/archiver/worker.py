"""
Archiver workers — QThread wrappers around ArchiverService.

All three workers share the same signal contract so ui.py can wire
them uniformly:

    log_message(str, str)         — level, message
    error_occurred(str)           — fatal error message
    download_complete()           — finished cleanly

Plus worker-specific signals (stats, progress, etc.).
"""

import logging
from datetime import datetime

from PySide6.QtCore import QThread, Signal

from modules.archiver.service import ArchiverService

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════
# Full download worker
# ═══════════════════════════════════════════════════════════════════


class ArchiverWorker(QThread):
    """Fetch a blog's posts and download all media."""

    log_message = Signal(str, str)
    stats_updated = Signal(dict)
    progress_range = Signal(int, int)   # fetch progress
    post_progress = Signal(int, int)    # post processing progress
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
        tags: str | None = None,
        date_filter: dict | None = None,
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

    def stop(self) -> None:
        self._stop_requested = True

    def run(self) -> None:
        service: ArchiverService | None = None
        try:
            service = ArchiverService(blog_name=self.blog_name, output_dir=self.output_dir)
            service.set_log_callback(lambda lvl, msg: self.log_message.emit(lvl, msg))

            if not service.is_ready:
                self.log_message.emit("ERROR", "Tumblr API key not configured.")
                self.download_complete.emit()
                return

            auth_mode = "OAuth" if service.has_oauth else "API key only"
            self.log_message.emit("INFO", f"🔑 Auth mode: {auth_mode}")
            service.reset_counters()

            posts = service.fetch_posts(
                limit=self.limit,
                content_type=self.content_type,
                batch_size=self.batch_size,
                progress_callback=lambda c, t: self.progress_range.emit(c, t),
                stop_flag=lambda: self._stop_requested,
                tags=self.tags,
            )

            if self._stop_requested:
                self.log_message.emit("INFO", "Download stopped by user.")
                self.download_complete.emit()
                return

            if not posts:
                self.log_message.emit("INFO", "No new posts to process.")
                self.download_complete.emit()
                return

            posts = self._apply_filters(posts)
            if not posts:
                self.log_message.emit("INFO", "No posts remaining after filters.")
                self.download_complete.emit()
                return

            total = len(posts)
            self.post_progress.emit(0, total)
            stopped = False

            for i, post in enumerate(posts):
                if self._stop_requested:
                    stopped = True
                    break
                post_id = str(post.get("id", f"unknown_{i}"))
                self.log_message.emit("INFO", f"[{i + 1}/{total}] Post {post_id}")
                service.process_post(
                    post, post_id,
                    parallel_count=self.parallel_count,
                    stop_flag=lambda: self._stop_requested,
                )
                self.post_progress.emit(i + 1, total)
                self.stats_updated.emit(service.get_stats())

            self.log_message.emit(
                "INFO",
                "⏹ Download stopped; incomplete posts can resume next run."
                if stopped or self._stop_requested else "✅ Download complete.",
            )
            self.stats_updated.emit(service.get_stats())
            self.download_complete.emit()

        except Exception as exc:
            logger.exception("Fatal error in archiver worker")
            self.error_occurred.emit(str(exc))
        finally:
            if service is not None:
                service.close()

    def _apply_filters(self, posts: list[dict]) -> list[dict]:
        original = len(posts)

        if self.skip_reblogs:
            posts = [p for p in posts if not p.get("reblogged_from_id")]
            if skipped := original - len(posts):
                self.log_message.emit("INFO", f"⏭ Skipped {skipped} reblogged post(s)")
                original = len(posts)

        if self.date_filter.get("from") or self.date_filter.get("to"):
            filtered = []
            for p in posts:
                ts = p.get("timestamp")
                if not ts:
                    filtered.append(p)
                    continue
                post_date = datetime.fromtimestamp(ts).date()
                if self.date_filter.get("from") and post_date < self.date_filter["from"]:
                    continue
                if self.date_filter.get("to") and post_date > self.date_filter["to"]:
                    continue
                filtered.append(p)
            if skipped := original - len(filtered):
                self.log_message.emit("INFO", f"⏭ Skipped {skipped} post(s) outside date range")
            posts = filtered
            original = len(posts)

        if self.tags:
            tag_list = [t.strip().lower() for t in self.tags.split(",") if t.strip()]
            if tag_list:
                filtered = [
                    p for p in posts
                    if any(tag in [t.lower() for t in p.get("tags", [])] for tag in tag_list)
                ]
                if skipped := original - len(filtered):
                    self.log_message.emit("INFO", f"⏭ Skipped {skipped} post(s) not matching tags")
                posts = filtered

        return posts


# ═══════════════════════════════════════════════════════════════════
# Single-post worker
# ═══════════════════════════════════════════════════════════════════


class SinglePostWorker(QThread):
    """Download specific post IDs, one at a time."""

    log_message = Signal(str, str)
    stats_updated = Signal(dict)
    download_complete = Signal()
    error_occurred = Signal(str)

    def __init__(self, blog_name: str, output_dir: str, post_ids: list[str], parent=None):
        super().__init__(parent)
        self.blog_name = blog_name
        self.output_dir = output_dir
        self.post_ids = post_ids
        self._stop_requested = False

    def stop(self) -> None:
        self._stop_requested = True

    def run(self) -> None:
        service: ArchiverService | None = None
        try:
            service = ArchiverService(blog_name=self.blog_name, output_dir=self.output_dir)
            service.set_log_callback(lambda lvl, msg: self.log_message.emit(lvl, msg))

            if not service.is_ready:
                self.log_message.emit("ERROR", "Tumblr API key not configured.")
                self.download_complete.emit()
                return

            service.reset_counters()
            for pid in self.post_ids:
                if self._stop_requested:
                    break
                self.log_message.emit("INFO", f"Processing post: {pid}")
                service.process_specific_post(pid)
                self.stats_updated.emit(service.get_stats())

            self.download_complete.emit()
        except Exception as exc:
            logger.exception("Fatal error in single-post worker")
            self.error_occurred.emit(str(exc))
        finally:
            if service is not None:
                service.close()


# ═══════════════════════════════════════════════════════════════════
# Rebuild worker
# ═══════════════════════════════════════════════════════════════════


class RebuildWorker(QThread):
    """Rebuild the downloads database from files on disk."""

    log_message = Signal(str, str)
    progress_update = Signal(int, int)
    download_complete = Signal()
    error_occurred = Signal(str)

    def __init__(self, blog_name: str, output_dir: str, parent=None):
        super().__init__(parent)
        self.blog_name = blog_name
        self.output_dir = output_dir
        self._stop_requested = False

    def stop(self) -> None:
        self._stop_requested = True

    def run(self) -> None:
        service: ArchiverService | None = None
        try:
            service = ArchiverService(blog_name=self.blog_name, output_dir=self.output_dir)
            service.set_log_callback(lambda lvl, msg: self.log_message.emit(lvl, msg))
            service.rebuild_database(
                progress_callback=lambda c, t: self.progress_update.emit(c, t),
                stop_flag=lambda: self._stop_requested,
            )
            self.download_complete.emit()
        except Exception as exc:
            logger.exception("Fatal error in rebuild worker")
            self.error_occurred.emit(str(exc))
        finally:
            if service is not None:
                service.close()
