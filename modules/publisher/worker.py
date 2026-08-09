"""
QThread worker for the Publisher module.
Thin wrapper — all logic in PublisherService.
"""

import logging

from PySide6.QtCore import QThread, Signal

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
        self._mature_override = "auto"
        self._mature_label = "safe"
        self._mature_sub_options = []

    def set_scan(self):
        self._mode = "scan"

    def set_upload_all(
        self,
        state: str = "queue",
        caption: str = None,
        use_npf: bool = False,
        mature_override: str = "auto",
        mature_label: str = "safe",
        mature_sub_options: list = None,
    ):
        self._mode = "upload_all"
        self._state = state
        self._caption = caption
        self._use_npf = use_npf
        self._mature_override = mature_override
        self._mature_label = mature_label
        self._mature_sub_options = mature_sub_options or []

    def set_upload_selected(
        self,
        items: list,
        state: str = "queue",
        use_npf: bool = False,
        mature_override: str = "auto",
        mature_label: str = "safe",
        mature_sub_options: list = None,
    ):
        self._mode = "upload_selected"
        self._items = items
        self._state = state
        self._use_npf = use_npf
        self._mature_override = mature_override
        self._mature_label = mature_label
        self._mature_sub_options = mature_sub_options or []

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

        count = service.upload_all(
            state=self._state,
            caption=self._caption,
            stop_flag=lambda: self._stop_requested,
            use_npf=self._use_npf,
            mature_override=self._mature_override,
            mature_label=self._mature_label,
            mature_sub_options=self._mature_sub_options,
        )

        self.upload_complete.emit(count)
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
            mature_override=self._mature_override,
            mature_label=self._mature_label,
            mature_sub_options=self._mature_sub_options,
        )
        self.upload_complete.emit(count)

    def stop(self):
        self._stop_requested = True