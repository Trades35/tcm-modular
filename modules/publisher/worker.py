"""
QThread worker for the Publisher module.
Supports NPF posts and legacy media uploads.
"""

import json
import logging
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .service import PublisherService
from .npf import NPFBuilder

logger = logging.getLogger(__name__)

API_BASE = "https://api.tumblr.com/v2"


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
        self._npf_builder = None
        self._media_files = {}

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

    def set_npf_post(self, builder: NPFBuilder, media_files: dict = None):
        """Set an NPF post to publish. media_files maps identifier -> local filepath."""
        self._mode = "npf_post"
        self._npf_builder = builder
        self._media_files = media_files or {}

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
            elif self._mode == "npf_post":
                self._run_npf_post(service)

            service.close()

        except Exception as e:
            logger.exception("Fatal error in publisher worker")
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
        self.scan_complete.emit([str(f) for f in new_files])

    def _run_upload_all(self, service: PublisherService):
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

    def _run_npf_post(self, service: PublisherService):
        """Run an NPF post using the standard endpoint with clean payload routing."""
        if self._stop_requested:
            return

        try:
            payload = self._npf_builder.build()
            blog = service._clean_blog_name()
            url = f"https://api.tumblr.com/v2/blog/{blog}/posts"

            opened_files = []
            try:
                files = {}
                if self._media_files:
                    for identifier, filepath in self._media_files.items():
                        fp = Path(filepath)
                        if fp.is_file():
                            fh = open(fp, "rb")
                            opened_files.append(fh)
                            files[identifier] = (fp.name, fh, service._get_mime_type(fp))

                if files:
                    # ── Mixed-Media Multipart Route ──────────────────────
                    data = {"json": json.dumps(payload)}
                    self.log_message.emit("INFO", "📤 Sending NPF mixed-media multipart request...")
                    resp = service._oauth.post(url, data=data, files=files, timeout=120)
                else:
                    # ── Pure Text Route ──────────────────────────────────
                    self.log_message.emit("INFO", "📤 Sending NPF pure text JSON request...")
                    resp = service._oauth.post(url, json=payload, timeout=60)

                if resp.status_code in (200, 201):
                    self.log_message.emit("INFO", "✅ NPF post published successfully.")
                    self.upload_complete.emit(1)
                    return True
                else:
                    error_detail = resp.text[:150]
                    self.log_message.emit("ERROR", f"NPF post failed: HTTP {resp.status_code} — {error_detail}")
                    self.upload_complete.emit(0)
                    return False
            finally:
                for fh in opened_files:
                    fh.close()
        except Exception as e:
            self.log_message.emit("ERROR", f"NPF post error: {e}")
            self.upload_complete.emit(0)
            return False

    def stop(self):
        self._stop_requested = True