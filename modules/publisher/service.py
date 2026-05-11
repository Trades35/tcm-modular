"""
Publisher service — upload engine with AI captions and queue management.
Pure logic, no PySide6 dependency. Uses Tumblr API + Google Gemini.
"""

import logging
import os
import shutil
import time
from pathlib import Path
from typing import Optional

from core.config import get_config
from core.database import Database

logger = logging.getLogger(__name__)


class PublisherService:
    """Uploads images from a queue folder to a Tumblr blog."""

    def __init__(self, blog_name: str, db: Optional[Database] = None):
        cfg = get_config()
        self.blog_name = blog_name
        self.queue_dir = Path(cfg.queue_dir)
        self.uploaded_dir = Path(cfg.uploaded_dir)
        self.queue_dir.mkdir(parents=True, exist_ok=True)
        self.uploaded_dir.mkdir(parents=True, exist_ok=True)

        self.db = db or Database(self.queue_dir.parent / "publisher.db")
        self.db.init_tables()

        self.client = None
        if cfg.has_tumblr_keys:
            try:
                import pytumblr
                self.client = pytumblr.TumblrRestClient(
                    cfg.tumblr_consumer_key,
                    cfg.tumblr_consumer_secret,
                    cfg.tumblr_oauth_token,
                    cfg.tumblr_oauth_secret,
                )
            except ImportError:
                logger.error("pytumblr not installed")
            except Exception as e:
                logger.error(f"Failed to init Tumblr client: {e}")

    @property
    def is_ready(self) -> bool:
        return self.client is not None

    # ═══════════════════════════════════════════════════════════════
    # QUEUE SCANNING
    # ═══════════════════════════════════════════════════════════════

    def scan_queue(self) -> list:
        """Scan queue folder for new files. Returns list of file paths."""
        if not self.queue_dir.exists():
            return []

        found = []
        for fname in sorted(os.listdir(self.queue_dir)):
            filepath = self.queue_dir / fname
            if not filepath.is_file():
                continue

            filehash = self._hash_file(filepath)
            if self.db.is_file_queued(filehash):
                continue

            found.append(filepath)

        return found

    def register_files(self, filepaths: list) -> int:
        """Register new files in the database. Returns count added."""
        count = 0
        for fp in filepaths:
            try:
                filehash = self._hash_file(fp)
                if not self.db.is_file_queued(filehash):
                    self.db.register_upload(fp.name, filehash)
                    count += 1
                    logger.info(f"  [queued] {fp.name}")
            except Exception as e:
                logger.error(f"  [error] {fp.name} — {e}")
        return count

    # ═══════════════════════════════════════════════════════════════
    # AI CAPTION (Gemini)
    # ═══════════════════════════════════════════════════════════════

    def generate_caption(self, filepath: str) -> Optional[str]:
        """Generate an AI caption with retry logic."""
        cfg = get_config()
        if not cfg.ai_enabled or not cfg.has_gemini_key:
            return None

        api_key = cfg.ai_gemini_api_key
        model_name = cfg.ai_model
        prompt = cfg.ai_prompt

        for attempt in range(3):
            try:
                import google.generativeai as genai
                from PIL import Image

                genai.configure(api_key=api_key)
                model = genai.GenerativeModel(model_name)
                img = Image.open(filepath)

                response = model.generate_content([prompt, img])

                if response and response.text:
                    caption = response.text.strip().replace('"', "")
                    if len(caption) > 300:
                        caption = caption[:297] + "..."
                    return caption

                if attempt < 2:
                    time.sleep(2 ** attempt)

            except ImportError:
                logger.warning("google-generativeai not installed")
                return None
            except Exception as e:
                logger.warning(f"Gemini attempt {attempt + 1} failed: {e}")
                if attempt < 2:
                    time.sleep(2 ** attempt)

        return None

    # ═══════════════════════════════════════════════════════════════
    # UPLOAD
    # ═══════════════════════════════════════════════════════════════

    def upload_all(self, state: str = "queue", caption: str = None, stop_flag=None) -> int:
        """Upload all queued files. Returns number of successful uploads."""
        if not self.is_ready:
            logger.error("Publisher not ready — check API keys.")
            return 0

        rows = self.db.get_queued_files()
        if not rows:
            logger.info("No queued files to upload.")
            return 0

        cfg = get_config()
        use_ai = not caption and cfg.ai_enabled and cfg.has_gemini_key

        if use_ai:
            logger.info("🤖 Gemini AI captions enabled — generating per image...")

        total = len(rows)
        logger.info(f"Uploading {total} file(s) to {self.blog_name}...")
        success = 0

        for i, row in enumerate(rows):
            if stop_flag and stop_flag():
                logger.info("Upload aborted.")
                break

            row_id, filename = row[0], row[1]
            filepath = self.queue_dir / filename

            if not filepath.exists():
                logger.warning(f"  [skipped] {filename} — file not found.")
                continue

            img_caption = caption
            if use_ai:
                logger.info(f"  🤖 Generating caption for {filename}...")
                img_caption = self.generate_caption(str(filepath))
                if img_caption:
                    logger.info(f"  📝 Caption: {img_caption}")

            try:
                self.client.create_photo(
                    self.blog_name,
                    state=state,
                    data=str(filepath),
                    caption=img_caption or "",
                )

                dest = self.uploaded_dir / filename
                shutil.move(str(filepath), str(dest))
                self.db.mark_uploaded(filename)

                logger.info(f"  [uploaded] {filename}")
                success += 1
                time.sleep(2)

            except Exception as e:
                logger.error(f"  [error] {filename} — {e}")

        logger.info(f"Done. {success}/{total} uploaded successfully.")
        return success

    def upload_selected(self, items: list, state: str = "queue", stop_flag=None) -> int:
        """Upload selected files with per-file captions and tags."""
        if not self.is_ready:
            logger.error("Publisher not ready — check API keys.")
            return 0

        total = len(items)
        logger.info(f"Uploading {total} selected file(s) to {self.blog_name}...")
        success = 0

        for i, (filepath, caption, tags) in enumerate(items):
            if stop_flag and stop_flag():
                break

            if not os.path.exists(filepath):
                logger.warning(f"  [skipped] {Path(filepath).name} — file not found.")
                continue

            try:
                tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else None

                self.client.create_photo(
                    self.blog_name,
                    state=state,
                    data=filepath,
                    caption=caption or "",
                    tags=tag_list,
                )

                dest = self.uploaded_dir / Path(filepath).name
                shutil.move(filepath, str(dest))

                logger.info(f"  [uploaded] {Path(filepath).name}")
                if caption:
                    logger.info(f"  📝 Caption: {caption}")
                if tags:
                    logger.info(f"  🏷 Tags: {tags}")
                success += 1
                time.sleep(2)

            except Exception as e:
                logger.error(f"  [error] {Path(filepath).name} — {e}")

        logger.info(f"Done. {success}/{total} uploaded successfully.")
        return success

    def get_queue_status(self) -> dict:
        return self.db.get_upload_status()

    def clear_queue(self):
        self.db.clear_queue()

    def close(self):
        pass

    @staticmethod
    def _hash_file(filepath: Path) -> str:
        import hashlib
        h = hashlib.sha256()
        with open(filepath, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()