"""
QThread worker for the Publisher module.
Thin wrapper — all logic in PublisherService.
"""

import logging
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from core.config import get_config
from .service import PublisherService

logger = logging.getLogger(__name__)


class PublisherWorker(QThread):
    """Runs publisher operations off the GUI thread."""

    log_message = Signal(str, str)
    progress_update = Signal(int, int)
    scan_complete = Signal(list)
    upload_complete = Signal(int)
    status_update = Signal(dict)
    caption_generated = Signal()
    error_occurred = Signal(str)

    def __init__(self, blog_name: str, parent=None):
        super().__init__(parent)
        self.blog_name = blog_name
        self._stop_requested = False
        self._mode = "scan"
        self._state = "queue"
        self._caption = None
        self._items = None
        self._use_npf = False

    def set_scan(self):
        self._mode = "scan"

    def set_upload_all(self, state: str = "queue", caption: str = None, use_npf: bool = False):
        self._mode = "upload_all"
        self._state = state
        self._caption = caption
        self._use_npf = use_npf

    def set_upload_selected(self, items: list, state: str = "queue", use_npf: bool = False):
        self._mode = "upload_selected"
        self._items = items
        self._state = state
        self._use_npf = use_npf

    def run(self):
        try:
            service = PublisherService(blog_name=self.blog_name)
            service._log_callback = lambda level, msg: self.log_message.emit(level, msg)
            service._progress_callback = lambda cur, tot: self.progress_update.emit(cur, tot)

            if not service.is_ready:
                self.error_occurred.emit(
                    "Tumblr API keys not configured. Please set them in Settings."
                )
                service.close()
                return

            if self._mode == "scan":
                self._run_scan(service)
            elif self._mode == "upload_all":
                self._run_upload_all(service)
            elif self._mode == "upload_selected":
                self._run_upload_selected(service)

            service.close()

        except Exception as e:
            logger.exception("Fatal error in publisher worker")
            self.error_occurred.emit(str(e))

    def _run_scan(self, service: PublisherService):
        """Scan for new files in the queue folder."""
        service._log("INFO", f"Scanning queue folder: {service.queue_dir}")
        new_files = service.scan_queue()

        if new_files:
            service._log("INFO", f"Found {len(new_files)} new file(s).")
            service.register_files(new_files)
        else:
            service._log("INFO", "No new files found.")

        status = service.get_queue_status()
        self.status_update.emit(status)
        self.scan_complete.emit([str(f) for f in new_files])

    def _run_upload_all(self, service: PublisherService):
        """Upload all queued files."""
        if self._stop_requested:
            return

        cfg = get_config()
        use_ai = not self._caption and cfg.ai_enabled and cfg.has_gemini_key

        if use_ai:
            service._log("INFO", "🤖 Gemini AI captions enabled — generating per image...")

        if self._use_npf:
            service._log("INFO", "📦 Using NPF content block format")

        rows = service.db.get_queued_files()
        if not rows:
            service._log("INFO", "No queued files to upload.")
            self.upload_complete.emit(0)
            return

        total = len(rows)
        service._log("INFO", f"Uploading {total} file(s) to {service.blog_name}...")
        success = 0

        for i, row in enumerate(rows):
            if self._stop_requested:
                service._log("INFO", "Upload aborted.")
                break

            row_id = row[0]
            filename = row[1]
            filepath = service.queue_dir / filename

            if not filepath.exists():
                service._log("WARNING", f"  [skipped] {filename} — file not found.")
                continue

            img_caption = self._caption
            if use_ai:
                service._log("INFO", f"  🤖 Generating caption for {filename}...")
                img_caption = service.generate_caption(str(filepath))
                if img_caption:
                    service._log("INFO", f"  📝 Caption: {img_caption}")
                    self.caption_generated.emit()

            if self._use_npf:
                ok = service._upload_npf(str(filepath), self._state, img_caption or "")
            else:
                ok = service._upload_smart(str(filepath), self._state, img_caption or "")

            if ok:
                dest = service.uploaded_dir / filename
                shutil.move(str(filepath), str(dest))
                service.db.mark_uploaded(filename)

                service._log("INFO", f"  ✅ [uploaded] {filename}")
                success += 1
                self.progress_update.emit(i + 1, total)
                time.sleep(2)
            else:
                service._log("ERROR", f"  ❌ [error] {filename}")

        service._log("INFO", f"✅ Done. {success}/{total} uploaded successfully.")
        self.upload_complete.emit(success)
        self.status_update.emit(service.get_queue_status())

    def _run_upload_selected(self, service: PublisherService):
        """Upload selected files."""
        if self._stop_requested:
            return

        count = service.upload_selected(
            items=self._items,
            state=self._state,
            stop_flag=lambda: self._stop_requested,
            use_npf=self._use_npf,
        )
        self.upload_complete.emit(count)

    def stop(self):
        self._stop_requested = True