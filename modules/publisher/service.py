"""
Publisher engine — uploads queued images/videos to Tumblr with AI captions.
Dual-mode: legacy create_photo + NPF content blocks for mixed media.
Uses direct OAuth 1.0a API calls — bypasses pytumblr for reliability.
"""

import hashlib
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Optional, List, Tuple

from requests_oauthlib import OAuth1Session

from core.config import get_config
from .database import PublisherDatabase

logger = logging.getLogger(__name__)

API_BASE = "https://api.tumblr.com/v2"


def hash_file(filepath: Path) -> str:
    """SHA-256 hash of a file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class PublisherService:
    """Uploads images/videos from a queue folder to a Tumblr blog."""

    def __init__(self, blog_name: str, db_path: Optional[Path] = None):
        cfg = get_config()
        self.blog_name = blog_name
        self.cfg = cfg

        pub_settings = cfg.publisher_settings

        self.queue_dir = Path(pub_settings.get("queue_dir", "queue"))
        self.uploaded_dir = Path(pub_settings.get("uploaded_dir", "uploaded"))
        self.queue_dir.mkdir(parents=True, exist_ok=True)
        self.uploaded_dir.mkdir(parents=True, exist_ok=True)

        if db_path is None:
            db_path = self.queue_dir.parent / "publisher.db"
        self.db = PublisherDatabase(db_path)
        self.db.init_tables()

        # OAuth session for direct API calls
        self._oauth = None
        if cfg.has_tumblr_keys:
            self._oauth = OAuth1Session(
                cfg.tumblr_consumer_key,
                client_secret=cfg.tumblr_consumer_secret,
                resource_owner_key=cfg.tumblr_oauth_token,
                resource_owner_secret=cfg.tumblr_oauth_secret,
            )
            logger.info("Publisher OAuth session initialized")

        self._log_callback = None
        self._progress_callback = None

    def _log(self, level: str, message: str):
        log_func = getattr(logger, level.lower(), logger.info)
        log_func(message)
        if self._log_callback:
            self._log_callback(level, message)

    def _progress(self, current: int, total: int):
        if self._progress_callback:
            self._progress_callback(current, total)

    @property
    def is_ready(self) -> bool:
        return self._oauth is not None

    def _clean_blog_name(self) -> str:
        """Remove .tumblr.com and protocol from blog name."""
        name = self.blog_name
        name = name.replace("https://", "").replace("http://", "")
        name = name.replace(".tumblr.com", "")
        name = name.strip("/")
        return name

    # ═══════════════════════════════════════════════════════════════
    # BLOG DISCOVERY
    # ═══════════════════════════════════════════════════════════════

    def get_user_blogs(self) -> list:
        """Fetch list of blogs the authenticated user can post to."""
        if not self.is_ready:
            return []

        try:
            import requests as req
            resp = self._oauth.get(f"{API_BASE}/user/info", timeout=30)
            resp.raise_for_status()
            data = resp.json()
            user = data.get("response", {}).get("user", {})
            blogs = []

            primary_name = user.get("name", "")
            if primary_name:
                blogs.append({
                    "name": primary_name,
                    "title": user.get("title", primary_name),
                    "primary": True,
                })

            for blog in user.get("blogs", []):
                name = blog.get("name", "")
                if name and name != primary_name:
                    blogs.append({
                        "name": name,
                        "title": blog.get("title", name),
                        "primary": False,
                    })

            return blogs
        except Exception as e:
            logger.error(f"Failed to fetch user blogs: {e}")
            return []

    # ═══════════════════════════════════════════════════════════════
    # QUEUE SCANNING
    # ═══════════════════════════════════════════════════════════════

    def scan_queue(self) -> List[Path]:
        if not self.queue_dir.exists():
            return []

        found = []
        for fname in sorted(os.listdir(self.queue_dir)):
            filepath = self.queue_dir / fname
            if not filepath.is_file():
                continue

            if fname.startswith('.') or filepath.suffix.lower() not in (
                '.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp',
                '.mp4', '.webm', '.mov',
            ):
                continue

            filehash = hash_file(filepath)
            if self.db.is_file_queued(filehash):
                continue

            found.append(filepath)

        return found

    def register_files(self, filepaths: List[Path]) -> int:
        count = 0
        for fp in filepaths:
            try:
                filehash = hash_file(fp)
                if not self.db.is_file_queued(filehash):
                    self.db.register_upload(fp.name, filehash)
                    count += 1
                    self._log("INFO", f"  [queued] {fp.name}")
            except Exception as e:
                self._log("ERROR", f"  [error] {fp.name} — {e}")
        return count

    # ═══════════════════════════════════════════════════════════════
    # AI CAPTION (Gemini)
    # ═══════════════════════════════════════════════════════════════

    def generate_caption(self, filepath: str) -> Optional[str]:
        """Generate an AI caption using Google Gemini with retry logic."""
        cfg = get_config()
        if not cfg.ai_enabled or not cfg.has_gemini_key:
            return None

        api_key = cfg.ai_gemini_api_key
        model_name = cfg.ai_model
        prompt = cfg.ai_prompt

        for attempt in range(3):
            try:
                from google import genai
                from PIL import Image

                client = genai.Client(api_key=api_key)
                img = Image.open(filepath)

                response = client.models.generate_content(
                    model=model_name,
                    contents=[prompt, img],
                )

                if response and response.text:
                    caption = response.text.strip().replace('"', "")
                    if len(caption) > 300:
                        caption = caption[:297] + "..."
                    return caption

                if attempt < 2:
                    time.sleep(2 ** attempt)

            except ImportError:
                self._log("WARNING", "google-genai not installed")
                return None
            except Exception as e:
                self._log("WARNING", f"Gemini attempt {attempt + 1} failed: {e}")
                if attempt < 2:
                    time.sleep(2 ** attempt)

        return None

    # ═══════════════════════════════════════════════════════════════
    # UPLOAD — LEGACY (direct API, bypasses pytumblr)
    # ═══════════════════════════════════════════════════════════════

    def _upload_legacy(self, filepath: str, state: str, caption: str, tags: list = None) -> bool:
        """Upload using direct Tumblr API call with OAuth 1.0a."""
        import requests as req

        blog = self._clean_blog_name()
        url = f"{API_BASE}/blog/{blog}/post"

        try:
            with open(filepath, "rb") as f:
                files = {"data": (Path(filepath).name, f)}
                data = {
                    "type": "photo",
                    "state": state,
                    "caption": caption or "",
                    "tags": ",".join(tags) if tags else "",
                }
                resp = self._oauth.post(url, data=data, files=files, timeout=60)

            if resp.status_code == 201:
                return True
            else:
                self._log("ERROR", f"Upload failed: HTTP {resp.status_code} — {resp.text[:200]}")
                return False
        except Exception as e:
            self._log("ERROR", f"Upload failed: {e}")
            return False

    # ═══════════════════════════════════════════════════════════════
    # UPLOAD — NPF (content blocks, video support)
    # ═══════════════════════════════════════════════════════════════

    def _upload_npf(self, filepath: str, state: str, caption: str, tags: list = None) -> bool:
        """Upload using NPF content blocks. Handles both images and videos."""
        blog = self._clean_blog_name()
        ext = Path(filepath).suffix.lower()
        is_video = ext in (".mp4", ".webm", ".mov")

        # For images, legacy is simpler and more reliable
        if not is_video:
            return self._upload_legacy(filepath, state, caption, tags)

        # For video — try multiple endpoints
        try:
            import requests as req

            media_type = "video/mp4"
            if ext == ".webm":
                media_type = "video/webm"
            elif ext == ".mov":
                media_type = "video/quicktime"

            # Attempt 1: Dedicated video upload endpoint
            upload_url = f"{API_BASE}/blog/{blog}/posts/video"
            with open(filepath, "rb") as f:
                files = {"data": (Path(filepath).name, f, media_type)}
                data = {
                    "state": state,
                    "caption": caption or "",
                    "tags": ",".join(tags) if tags else "",
                }
                resp = self._oauth.post(upload_url, data=data, files=files, timeout=120)

            if resp.status_code == 201:
                return True

            # Attempt 2: General post endpoint with type=video
            alt_url = f"{API_BASE}/blog/{blog}/post"
            with open(filepath, "rb") as f:
                files = {"data": (Path(filepath).name, f, media_type)}
                data = {
                    "type": "video",
                    "state": state,
                    "caption": caption or "",
                    "tags": ",".join(tags) if tags else "",
                }
                resp = self._oauth.post(alt_url, data=data, files=files, timeout=120)

            if resp.status_code == 201:
                return True

            # Both failed
            self._log("ERROR", f"Video upload failed: HTTP {resp.status_code} — {resp.text[:200]}")
            return False

        except Exception as e:
            self._log("ERROR", f"Video upload failed: {e}")
            return False

    # ═══════════════════════════════════════════════════════════════
    # UPLOAD — Smart (auto-selects legacy vs NPF)
    # ═══════════════════════════════════════════════════════════════

    def _upload_smart(self, filepath: str, state: str, caption: str, tags: list = None) -> bool:
        """Auto-select the best upload method based on file type."""
        ext = Path(filepath).suffix.lower()
        is_video = ext in (".mp4", ".webm", ".mov")

        if is_video:
            self._log("INFO", f"  🎬 Using NPF upload for video: {Path(filepath).name}")
            return self._upload_npf(filepath, state, caption, tags)
        else:
            return self._upload_legacy(filepath, state, caption, tags)

    # ═══════════════════════════════════════════════════════════════
    # UPLOAD ALL
    # ═══════════════════════════════════════════════════════════════

    def upload_all(
        self,
        state: str = "queue",
        caption: str = None,
        stop_flag=None,
        use_npf: bool = False,
    ) -> int:
        if not self.is_ready:
            self._log("ERROR", "Publisher not ready — check API keys.")
            return 0

        rows = self.db.get_queued_files()
        if not rows:
            self._log("INFO", "No queued files to upload.")
            return 0

        cfg = get_config()
        use_ai = not caption and cfg.ai_enabled and cfg.has_gemini_key

        if use_ai:
            self._log("INFO", "🤖 Gemini AI captions enabled — generating per image...")

        total = len(rows)
        self._log("INFO", f"Uploading {total} file(s) to {self.blog_name}...")
        if use_npf:
            self._log("INFO", "📦 Using NPF content block format")
        success = 0

        for i, row in enumerate(rows):
            if stop_flag and stop_flag():
                self._log("INFO", "Upload aborted by user.")
                break

            row_id = row[0]
            filename = row[1]
            stored_caption = row[2] if len(row) > 2 else ""
            stored_tags = row[3] if len(row) > 3 else ""

            filepath = self.queue_dir / filename

            if not filepath.exists():
                self._log("WARNING", f"  [skipped] {filename} — file not found.")
                continue

            img_caption = caption or stored_caption
            if use_ai and not img_caption:
                self._log("INFO", f"  🤖 Generating caption for {filename}...")
                img_caption = self.generate_caption(str(filepath))
                if img_caption:
                    self._log("INFO", f"  📝 Caption: {img_caption}")

            tags_list = None
            if stored_tags:
                tags_list = [t.strip() for t in stored_tags.split(",") if t.strip()]

            # Select upload method
            if use_npf:
                ok = self._upload_npf(str(filepath), state, img_caption or "", tags_list)
            else:
                ok = self._upload_smart(str(filepath), state, img_caption or "", tags_list)

            if ok:
                dest = self.uploaded_dir / filename
                shutil.move(str(filepath), str(dest))
                self.db.mark_uploaded(filename)

                self._log("INFO", f"  ✅ [uploaded] {filename}")
                success += 1
                self._progress(i + 1, total)
                time.sleep(2)
            else:
                self._log("ERROR", f"  ❌ [error] {filename}")

        self._log("INFO", f"✅ Done. {success}/{total} uploaded successfully.")
        return success

    def upload_selected(
        self,
        items: List[Tuple[str, str, str]],
        state: str = "queue",
        stop_flag=None,
        use_npf: bool = False,
    ) -> int:
        if not self.is_ready:
            self._log("ERROR", "Publisher not ready — check API keys.")
            return 0

        total = len(items)
        self._log("INFO", f"Uploading {total} selected file(s) to {self.blog_name}...")
        success = 0

        for i, (filepath, caption, tags) in enumerate(items):
            if stop_flag and stop_flag():
                self._log("INFO", "Upload aborted by user.")
                break

            if not os.path.exists(filepath):
                self._log("WARNING", f"  [skipped] {Path(filepath).name} — file not found.")
                continue

            try:
                tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else None

                if use_npf:
                    ok = self._upload_npf(filepath, state, caption or "", tag_list)
                else:
                    ok = self._upload_smart(filepath, state, caption or "", tag_list)

                if ok:
                    dest = self.uploaded_dir / Path(filepath).name
                    shutil.move(filepath, str(dest))

                    self._log("INFO", f"  ✅ [uploaded] {Path(filepath).name}")
                    if caption:
                        self._log("INFO", f"  📝 Caption: {caption}")
                    if tags:
                        self._log("INFO", f"  🏷 Tags: {tags}")
                    success += 1
                    self._progress(i + 1, total)
                    time.sleep(2)

            except Exception as e:
                self._log("ERROR", f"  ❌ [error] {Path(filepath).name} — {e}")

        self._log("INFO", f"✅ Done. {success}/{total} uploaded successfully.")
        return success

    def get_queue_status(self) -> dict:
        return self.db.get_upload_status()

    def clear_queue(self):
        self.db.clear_queue()

    def close(self):
        if self.db:
            self.db.close()