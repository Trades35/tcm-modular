# tcm-modular-beta/modules/publisher/worker.py
"""QThread worker for the Publisher module with event emissions."""

import logging
import shutil
import time

from PySide6.QtCore import QThread, Signal

from .service import PublisherService
from core.events import emit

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

    def set_scan(self):
        self._mode = "scan"

    def set_upload_all(self, state: str = "queue", caption: str = None):
        self._mode = "upload_all"
        self._state = state
        self._caption = caption

    def set_upload_selected(self, items: list, state: str = "queue"):
        self._mode = "upload_selected"
        self._items = items
        self._state = state

    def run(self):
        try:
            service = PublisherService(blog_name=self.blog_name)

            if not service.is_ready:
                self.error_occurred.emit("Tumblr API keys not configured. Please set them in Settings.")
                service.close()
                return

            if self._mode == "scan":
                emit("publisher.scan_start", {"blog": self.blog_name})
                
                new_files = service.scan_queue()
                if new_files:
                    service.register_files(new_files)
                    self.log_message.emit("INFO", f"Found {len(new_files)} new file(s).")
                else:
                    self.log_message.emit("INFO", "No new files found.")

                status = service.get_queue_status()
                self.status_update.emit(status)
                self.scan_complete.emit([str(f) for f in new_files])
                
                emit("publisher.scan_complete", {"blog": self.blog_name, "files_found": len(new_files)})

            elif self._mode == "upload_all":
                if self._stop_requested:
                    service.close()
                    return

                # Emit upload start event
                emit("publisher.upload_start", {"blog": self.blog_name, "mode": "all"})

                rows = service.db.get_queued_files()
                if not rows:
                    self.log_message.emit("INFO", "No queued files to upload.")
                    self.upload_complete.emit(0)
                    emit("publisher.upload_complete", {"blog": self.blog_name, "success": 0, "total": 0})
                    service.close()
                    return

                total = len(rows)
                self.log_message.emit("INFO", f"Uploading {total} file(s) to {service.blog_name}...")
                success = 0

                from core.config import get_config
                cfg = get_config()
                use_ai = not self._caption and cfg.ai_enabled and cfg.has_gemini_key

                if use_ai:
                    self.log_message.emit("INFO", "🤖 Gemini AI captions enabled — generating per image...")

                for i, row in enumerate(rows):
                    if self._stop_requested:
                        break

                    row_id, filename = row[0], row[1]
                    filepath = service.queue_dir / filename

                    if not filepath.exists():
                        self.log_message.emit("WARNING", f"  [skipped] {filename} — file not found.")
                        continue

                    img_caption = self._caption
                    if use_ai:
                        self.log_message.emit("INFO", f"  🤖 Generating caption for {filename}...")
                        img_caption = service.generate_caption(str(filepath))
                        if img_caption:
                            self.log_message.emit("INFO", f"  📝 Caption: {img_caption}")
                            self.caption_generated.emit()

                    try:
                        service.client.create_photo(
                            service.blog_name,
                            state=self._state,
                            data=str(filepath),
                            caption=img_caption or "",
                        )

                        dest = service.uploaded_dir / filename
                        shutil.move(str(filepath), str(dest))
                        service.db.mark_uploaded(filename)

                        self.log_message.emit("INFO", f"  [uploaded] {filename}")
                        
                        # Emit file uploaded event
                        emit("publisher.file_uploaded", {
                            "blog": self.blog_name,
                            "filename": filename,
                            "caption": img_caption or "",
                            "state": self._state,
                        })
                        
                        success += 1
                        self.progress_update.emit(i + 1, total)
                        time.sleep(2)

                    except Exception as e:
                        self.log_message.emit("ERROR", f"  [error] {filename} — {e}")

                self.log_message.emit("INFO", f"Done. {success}/{total} uploaded successfully.")
                
                # Emit upload complete event
                emit("publisher.upload_complete", {
                    "blog": self.blog_name,
                    "success": success,
                    "total": total,
                    "mode": "all",
                })
                
                self.upload_complete.emit(success)
                self.status_update.emit(service.get_queue_status())

            elif self._mode == "upload_selected":
                if self._stop_requested:
                    service.close()
                    return

                total = len(self._items) if self._items else 0
                
                # Emit upload start event
                emit("publisher.upload_start", {"blog": self.blog_name, "mode": "selected", "total": total})

                count = service.upload_selected(
                    items=self._items,
                    state=self._state,
                    stop_flag=lambda: self._stop_requested,
                )
                
                # Emit upload complete event
                emit("publisher.upload_complete", {
                    "blog": self.blog_name,
                    "success": count,
                    "total": total,
                    "mode": "selected",
                })
                
                self.upload_complete.emit(count)

            service.close()

        except Exception as e:
            logger.exception("Fatal error in publisher worker")
            emit("publisher.error", {"blog": self.blog_name, "error": str(e)})
            self.error_occurred.emit(str(e))

    def stop(self):
        self._stop_requested = True