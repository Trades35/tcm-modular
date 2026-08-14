"""
Automator worker — runs queue operations off the GUI thread.
"""

import logging
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ..publisher.service import PublisherService

logger = logging.getLogger(__name__)


class AutomatorWorker(QThread):
    """Runs automator operations off the GUI thread."""

    log_message = Signal(str, str)
    progress_update = Signal(int, int)
    scan_complete = Signal(list)
    upload_complete = Signal(int)
    status_update = Signal(dict)
    error_occurred = Signal(str)

    def __init__(self, blog_name: str, parent=None):
        super().__init__(parent)
        self.blog_name = blog_name
        self._stop_requested = False
        self._mode = "scan"
        self._items = None
        self._caption = None

    def set_scan(self):
        self._mode = "scan"

    def set_upload_all(self, caption: str = None):
        self._mode = "upload_all"
        self._caption = caption

    def set_upload_selected(self, items: list, caption: str = None):
        self._mode = "upload_selected"
        self._items = items
        self._caption = caption

    def run(self):
        try:
            service = PublisherService(blog_name=self.blog_name)
            service._log_callback = lambda level, msg: self.log_message.emit(level, msg)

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
            logger.exception("Fatal error in automator worker")
            self.error_occurred.emit(str(e))

    def _run_scan(self, service: PublisherService):
        service._log("INFO", f"Scanning queue folder: {service.queue_dir}")
        new_files = service.scan_queue()

        if new_files:
            service._log("INFO", f"Found {len(new_files)} new file(s).")
            service.register_files(new_files)
        else:
            service._log("INFO", "No new files found.")

        status = service.get_queue_status()
        self.status_update.emit(status)
        self.scan_complete.emit([str(f[0]) for f in new_files])

    def _run_upload_all(self, service: PublisherService):
        if self._stop_requested:
            return

        count = service.upload_all(
            state="queue",
            caption=self._caption,
            stop_flag=lambda: self._stop_requested,
            use_npf=True,
            mature_override="auto",
        )

        self.upload_complete.emit(count)
        self.status_update.emit(service.get_queue_status())

    def _run_upload_selected(self, service: PublisherService):
        if self._stop_requested:
            return

        count = service.upload_selected(
            items=self._items,
            state="queue",
            stop_flag=lambda: self._stop_requested,
            use_npf=True,
            mature_override="auto",
        )

        self.upload_complete.emit(count)
        self.status_update.emit(service.get_queue_status())

    def stop(self):
        self._stop_requested = True