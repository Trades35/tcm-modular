"""
QThread worker for Automator — uploads queue with quota enforcement.
"""

import logging
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from .service import AutomatorService
from .database import AutomatorDatabase
from core.config import get_config
from core.runtime import dev_mode_enabled

logger = logging.getLogger(__name__)


class UploadWorker(QThread):
    log_message = Signal(str, str)
    progress = Signal(int, int)
    quota_updated = Signal(dict)
    finished = Signal()
    error_occurred = Signal(str)

    def __init__(self, blog_name: str, db: AutomatorDatabase, use_ai: bool = True, parent=None):
        super().__init__(parent)
        self.blog_name = blog_name
        self.db = db
        self._stop = False

        cfg = get_config()
        self._gemini_key = cfg.get("ai_gemini_api_key", "")
        # Per-batch toggle overrides config: if user unchecked, do not use AI
        self._use_ai = use_ai and bool(cfg.get("ai_enabled", False)) and bool(self._gemini_key)

    def stop(self):
        self._stop = True

    def run(self):
        try:
            if dev_mode_enabled():
                self.log_message.emit(
                    "WARNING",
                    "Developer mode blocks live Tumblr uploads. Restart without --dev to upload.",
                )
                self.finished.emit()
                return
            service = AutomatorService(self.blog_name)
            files = self.db.get_pending_files()
            if not files:
                self.log_message.emit("INFO", "Queue is empty.")
                self.finished.emit()
                return

            total = len(files)
            mode = "AI captions" if self._use_ai else "raw (no AI)"
            self.log_message.emit("INFO", f"Starting upload of {total} files — mode: {mode}")

            for idx, file in enumerate(files):
                if self._stop:
                    self.log_message.emit("INFO", "Upload stopped by user.")
                    break

                quota = self.db.get_quota_status()
                filepath = file["filepath"]
                caption = (file.get("caption") or "").strip()

                if not caption and self._use_ai and quota["remaining"] > 0:
                    self.log_message.emit("INFO", f"🤖 Generating caption for {file['filename']}...")
                    caption = service.generate_caption(filepath) or ""
                    if caption:
                        self.db.increment_quota()
                        quota = self.db.get_quota_status()
                        self.quota_updated.emit(quota)
                        self.log_message.emit("INFO", f"✨ Caption: {caption[:80]}...")
                    else:
                        self.log_message.emit("WARNING", "Gemini returned no caption — uploading without.")
                elif not caption and self._use_ai and quota["remaining"] == 0:
                    self.log_message.emit("WARNING", "Gemini daily limit reached — uploading without caption.")

                folder_tags = file.get("folder_tag", "")
                tags = [tag.strip() for tag in folder_tags.split(",") if tag.strip()]

                self.log_message.emit("INFO", f"📤 Uploading {file['filename']}...")
                success, msg = service.upload_photo(filepath, caption, tags)

                if success:
                    current_path = Path(filepath)
                    uploaded_dir = Path(file["uploaded_dir"]) if file.get("uploaded_dir") else None
                    move_error = ""
                    if uploaded_dir:
                        try:
                            uploaded_dir.mkdir(parents=True, exist_ok=True)
                            target = uploaded_dir / current_path.name
                            if target.exists():
                                stem, suffix = current_path.stem, current_path.suffix
                                counter = 2
                                while target.exists():
                                    target = uploaded_dir / f"{stem} ({counter}){suffix}"
                                    counter += 1
                            shutil.move(str(current_path), str(target))
                            current_path = target
                            self.log_message.emit("INFO", f"📁 Moved to {target}")
                        except OSError as exc:
                            move_error = f"Uploaded, but could not move file: {exc}"
                            self.log_message.emit("WARNING", f"⚠ {file['filename']} was queued, but could not be moved: {exc}")
                    self.db.mark_uploaded(file["id"], caption, str(current_path), move_error)
                    self.log_message.emit("INFO", f"✅ {file['filename']} queued.")
                else:
                    self.db.update_file(file["id"], "failed", caption, msg)
                    self.log_message.emit("ERROR", f"❌ {msg}")

                self.progress.emit(idx + 1, total)
                time.sleep(1)

            self.finished.emit()
        except Exception as e:
            logger.exception("Upload worker crashed")
            self.error_occurred.emit(str(e))
