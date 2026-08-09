"""
Publisher service — upload engine with AI captions and queue management.
Pure logic, no PySide6 dependency.
Self-contained — creates its own database, no core file dependencies.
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

        # ── MIGRATION: Fix stale filename-only entries ─────────
        migrated = self.db.migrate_filename_to_path(self.queue_dir)
        if migrated:
            logger.info(f"Publisher: Migrated {migrated} stale queue entries to full paths.")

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
        name = self.blog_name
        name = name.replace("https://", "").replace("http://", "")
        name = name.replace(".tumblr.com", "")
        name = name.strip("/")
        return name

    def _get_full_path(self, file_path: str) -> Optional[Path]:
        """
        Get the full filesystem path for a database file_path.
        file_path: relative path from queue root (e.g., "cars/img.jpg")
        """
        full_path = self.queue_dir / file_path
        if full_path.exists():
            return full_path
        return None

    def _get_mature_label(self, subfolder: str, folder_tags: dict) -> str:
        """Determine mature label from folder name or folder tags."""
        # Check folder tags first (mature:adult or mature:safe)
        tags = folder_tags.get(subfolder, "")
        if "mature:adult" in tags:
            return "adult"
        if "mature:safe" in tags:
            return "safe"

        # Check folder name
        adult_folders = ["adult", "nsfw", "mature", "spicy", "18plus", "xxx"]
        if subfolder.lower() in adult_folders:
            return "adult"

        return "safe"

    # ═══════════════════════════════════════════════════════════════
    # BLOG DISCOVERY
    # ═══════════════════════════════════════════════════════════════

    def get_user_blogs(self) -> list:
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
    # QUEUE SCANNING — STORE RELATIVE PATH + MATURE LABEL
    # ═══════════════════════════════════════════════════════════════

    def scan_queue(self) -> List[Tuple[Path, str, str]]:
        """
        Scan queue folder and subfolders.
        Returns list of (full_path, relative_path, mature_label).
        Auto-creates folder tags for new subfolders.
        """
        if not self.queue_dir.exists():
            return []

        found = []
        folder_tags = self.db.get_folder_tags()
        existing_folders = set(folder_tags.keys())
        new_folders = []

        # ── Scan for new folders ──────────────────────────────────────
        for root, dirs, files in os.walk(self.queue_dir):
            for dirname in dirs:
                # Get the subfolder name (first level only)
                rel_path = Path(root).relative_to(self.queue_dir)
                if rel_path == Path("."):
                    subfolder = dirname
                else:
                    subfolder = str(rel_path / dirname)
                
                # Skip if already in database
                if subfolder in existing_folders:
                    continue
                
                # Skip if it's _general or hidden
                if subfolder.startswith("_") or subfolder.startswith("."):
                    continue
                
                # Auto-create tag
                auto_tag = subfolder.lower().replace("_", " ").replace("-", " ")
                self.db.set_folder_tags(subfolder, auto_tag)
                new_folders.append(subfolder)
                self._log("INFO", f"🆕 Auto-tag created: {subfolder} → {auto_tag}")

        if new_folders:
            self._log("INFO", f"📝 {len(new_folders)} new folder(s) auto-tagged. Review in Folder Auto-Tags section.")

        # ── Continue with normal scan ──────────────────────────────────
        for root, dirs, files in os.walk(self.queue_dir):
            for fname in sorted(files):
                filepath = Path(root) / fname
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

                # Store relative path from queue root
                relative_path = str(filepath.relative_to(self.queue_dir))
                subfolder = relative_path.split("/")[0] if "/" in relative_path else "_general"
                mature_label = self._get_mature_label(subfolder, folder_tags)

                found.append((filepath, relative_path, mature_label))

        return found

    def register_files(self, files: List[Tuple[Path, str, str]]) -> int:
        """
        Register new files with their relative paths, auto-tags, and mature label.
        files: list of (full_path, relative_path, mature_label)
        """
        count = 0
        folder_tags = self.db.get_folder_tags()

        for filepath, rel_path, mature_label in files:
            try:
                filehash = hash_file(filepath)
                if not self.db.is_file_queued(filehash):
                    # Extract subfolder from relative path
                    parts = Path(rel_path).parts
                    subfolder = "_general" if len(parts) == 1 else parts[0]
                    raw_tags = folder_tags.get(subfolder, "")
                    
                    # ── STRIP mature:xxx FROM TAGS ─────────────
                    clean_tags = []
                    for tag in raw_tags.split(","):
                        tag = tag.strip()
                        if tag and not tag.startswith("mature:"):
                            clean_tags.append(tag)
                    clean_tags_str = ", ".join(clean_tags)

                    self.db.register_upload(rel_path, filehash, tags=clean_tags_str, mature_label=mature_label)
                    count += 1
                    tag_info = f" [auto-tags: {clean_tags_str}]" if clean_tags_str else ""
                    folder_info = "" if subfolder == "_general" else f" (from {subfolder}/)"
                    mature_info = f" [mature: {mature_label}]" if mature_label != "safe" else ""
                    self._log("INFO", f"  [queued] {Path(rel_path).name}{folder_info}{tag_info}{mature_info}")
            except Exception as e:
                self._log("ERROR", f"  [error] {Path(rel_path).name} — {e}")
        return count

    # ═══════════════════════════════════════════════════════════════
    # AI CAPTION (Gemini)
    # ═══════════════════════════════════════════════════════════════

    def generate_caption(self, filepath: str) -> Optional[str]:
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
    # UPLOAD METHODS
    # ═══════════════════════════════════════════════════════════════

    def _upload_legacy(self, filepath: str, state: str, caption: str, tags: list = None) -> bool:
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

    def _upload_npf(
        self,
        filepath: str,
        state: str,
        caption: str,
        tags: list = None,
        mature_label: str = "safe",
        mature_sub_options: list = None,
    ) -> bool:
        blog = self._clean_blog_name()
        ext = Path(filepath).suffix.lower()
        is_video = ext in (".mp4", ".webm", ".mov")

        if not is_video:
            return self._upload_legacy(filepath, state, caption, tags)

        try:
            import requests as req
            media_type = "video/mp4"
            if ext == ".webm":
                media_type = "video/webm"
            elif ext == ".mov":
                media_type = "video/quicktime"

            upload_url = f"{API_BASE}/blog/{blog}/posts/video"
            with open(filepath, "rb") as f:
                files = {"data": (Path(filepath).name, f, media_type)}
                data = {
                    "state": state,
                    "caption": caption or "",
                    "tags": ",".join(tags) if tags else "",
                }
                # Add content label if mature
                if mature_label == "adult":
                    content_item = {"type": "video", "label": "adult"}
                    if mature_sub_options:
                        content_item["sub_labels"] = mature_sub_options
                    data["content"] = [content_item]

                resp = self._oauth.post(upload_url, data=data, files=files, timeout=120)

            if resp.status_code == 201:
                return True

            alt_url = f"{API_BASE}/blog/{blog}/post"
            with open(filepath, "rb") as f:
                files = {"data": (Path(filepath).name, f, media_type)}
                data = {
                    "type": "video",
                    "state": state,
                    "caption": caption or "",
                    "tags": ",".join(tags) if tags else "",
                }
                if mature_label == "adult":
                    content_item = {"type": "video", "label": "adult"}
                    if mature_sub_options:
                        content_item["sub_labels"] = mature_sub_options
                    data["content"] = [content_item]

                resp = self._oauth.post(alt_url, data=data, files=files, timeout=120)

            if resp.status_code == 201:
                return True

            self._log("ERROR", f"Video upload failed: HTTP {resp.status_code} — {resp.text[:200]}")
            return False
        except Exception as e:
            self._log("ERROR", f"Video upload failed: {e}")
            return False

    def _upload_smart(
        self,
        filepath: str,
        state: str,
        caption: str,
        tags: list = None,
        mature_label: str = "safe",
        mature_sub_options: list = None,
    ) -> bool:
        ext = Path(filepath).suffix.lower()
        is_video = ext in (".mp4", ".webm", ".mov")
        if is_video:
            self._log("INFO", f"  🎬 Using NPF upload for video: {Path(filepath).name}")
            return self._upload_npf(filepath, state, caption, tags, mature_label, mature_sub_options)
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
        mature_override: str = "auto",
        mature_label: str = "safe",
        mature_sub_options: list = None,
    ) -> int:
        """
        Upload all queued files.

        mature_override: "auto", "safe", "adult"
        mature_label: "safe", "adult" (from Content Labels dropdown)
        mature_sub_options: list of sub-labels ["drugs", "violence", "sexual"]
        """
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

        # Apply content label from UI if set to Mature
        final_mature_label = mature_label
        final_mature_sub_options = mature_sub_options or []

        success = 0

        for i, row in enumerate(rows):
            if stop_flag and stop_flag():
                self._log("INFO", "Upload aborted by user.")
                break

            row_id = row[0]           # id
            rel_path = row[1]         # relative path from queue root
            stored_caption = row[2] if len(row) > 2 else ""
            stored_tags = row[3] if len(row) > 3 else ""
            stored_mature = row[4] if len(row) > 4 else "safe"

            # Determine mature label (override > stored > auto)
            if mature_override == "safe":
                mature_to_use = "safe"
            elif mature_override == "adult":
                mature_to_use = "adult"
            else:  # "auto"
                mature_to_use = stored_mature

            # Get the full filesystem path
            filepath = self._get_full_path(rel_path)
            if filepath is None:
                self._log("WARNING", f"  [skipped] {rel_path} — file not found.")
                continue

            filename = Path(rel_path).name

            img_caption = caption or stored_caption
            if use_ai and not img_caption:
                # Skip AI caption for videos (Gemini can't read them)
                if filepath.suffix.lower() in (".mp4", ".webm", ".mov"):
                    self._log("INFO", f"  🎬 Video detected — skipping AI caption for {filename}")
                else:
                    self._log("INFO", f"  🤖 Generating caption for {filename}...")
                    img_caption = self.generate_caption(str(filepath))
                    if img_caption:
                        self._log("INFO", f"  📝 Caption: {img_caption}")

            tags_list = None
            if stored_tags:
                tags_list = [t.strip() for t in stored_tags.split(",") if t.strip()]

            if use_npf:
                ok = self._upload_npf(
                    str(filepath),
                    state,
                    img_caption or "",
                    tags_list,
                    mature_to_use,
                    final_mature_sub_options if mature_to_use == "adult" else [],
                )
            else:
                ok = self._upload_smart(
                    str(filepath),
                    state,
                    img_caption or "",
                    tags_list,
                    mature_to_use,
                    final_mature_sub_options if mature_to_use == "adult" else [],
                )

            if ok:
                # Move the file to uploaded, preserving the relative path
                dest = self.uploaded_dir / rel_path
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(filepath), str(dest))
                self.db.mark_uploaded(rel_path)
                mature_info = f" [mature: {mature_to_use}]" if mature_to_use != "safe" else ""
                if final_mature_sub_options and mature_to_use == "adult":
                    mature_info += f" [sub: {', '.join(final_mature_sub_options)}]"
                self._log("INFO", f"  ✅ [uploaded] {rel_path}{mature_info}")
                success += 1
                self._progress(i + 1, total)
                time.sleep(2)
            else:
                self._log("ERROR", f"  ❌ [error] {rel_path}")

        self._log("INFO", f"✅ Done. {success}/{total} uploaded successfully.")
        return success

    def upload_selected(
        self,
        items: List[Tuple[str, str, str]],
        state: str = "queue",
        stop_flag=None,
        use_npf: bool = False,
        mature_override: str = "auto",
        mature_label: str = "safe",
        mature_sub_options: list = None,
    ) -> int:
        """
        Upload selected files with per-file captions and tags.
        items: list of (rel_path, caption, tags)
        """
        if not self.is_ready:
            self._log("ERROR", "Publisher not ready — check API keys.")
            return 0

        total = len(items)
        self._log("INFO", f"Uploading {total} selected file(s) to {self.blog_name}...")

        final_mature_label = mature_label
        final_mature_sub_options = mature_sub_options or []

        success = 0

        for i, (rel_path, caption, tags) in enumerate(items):
            if stop_flag and stop_flag():
                break

            filepath = self._get_full_path(rel_path)
            if filepath is None or not filepath.exists():
                self._log("WARNING", f"  [skipped] {rel_path} — file not found.")
                continue

            try:
                tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else None

                # Determine mature label (override > stored > auto)
                if mature_override == "safe":
                    mature_to_use = "safe"
                elif mature_override == "adult":
                    mature_to_use = "adult"
                else:
                    # Try to get from database
                    mature_to_use = "safe"

                if use_npf:
                    ok = self._upload_npf(
                        str(filepath),
                        state,
                        caption or "",
                        tag_list,
                        mature_to_use,
                        final_mature_sub_options if mature_to_use == "adult" else [],
                    )
                else:
                    ok = self._upload_smart(
                        str(filepath),
                        state,
                        caption or "",
                        tag_list,
                        mature_to_use,
                        final_mature_sub_options if mature_to_use == "adult" else [],
                    )

                if ok:
                    dest = self.uploaded_dir / rel_path
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(filepath), str(dest))
                    mature_info = f" [mature: {mature_to_use}]" if mature_to_use != "safe" else ""
                    if final_mature_sub_options and mature_to_use == "adult":
                        mature_info += f" [sub: {', '.join(final_mature_sub_options)}]"
                    self._log("INFO", f"  ✅ [uploaded] {rel_path}{mature_info}")
                    success += 1
                    self._progress(i + 1, total)
                    time.sleep(2)

            except Exception as e:
                self._log("ERROR", f"  ❌ [error] {rel_path} — {e}")

        self._log("INFO", f"✅ Done. {success}/{total} uploaded successfully.")
        return success

    def get_queue_status(self) -> dict:
        return self.db.get_upload_status()

    def clear_queue(self):
        self.db.clear_queue()

    def close(self):
        if self.db:
            self.db.close()