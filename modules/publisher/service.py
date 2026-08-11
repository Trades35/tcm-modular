"""
Publisher service — upload engine with AI captions and queue management.
Pure logic, no PySide6 dependency.
Self-contained — creates its own database, no core file dependencies.
"""

import hashlib
import json
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Optional, List, Tuple, Dict, Any

from requests_oauthlib import OAuth1Session

from core.config import get_config
from .database import PublisherDatabase
from .npf import NPFBuilder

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

    DAILY_QUOTA_LIMIT = 20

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
        self._quota_callback = None

    def _log(self, level: str, message: str):
        log_func = getattr(logger, level.lower(), logger.info)
        log_func(message)
        if self._log_callback:
            self._log_callback(level, message)

    def _progress(self, current: int, total: int):
        if self._progress_callback:
            self._progress_callback(current, total)

    def _on_quota_used(self, count: int):
        if self._quota_callback:
            self._quota_callback(count)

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
        full_path = self.queue_dir / file_path
        if full_path.exists():
            return full_path
        return None

    def _get_mature_label(self, subfolder: str, folder_tags: dict) -> str:
        tags = folder_tags.get(subfolder, "")
        if "mature:adult" in tags:
            return "adult"
        if "mature:safe" in tags:
            return "safe"
        adult_folders = ["adult", "nsfw", "mature", "spicy", "18plus", "xxx"]
        if subfolder.lower() in adult_folders:
            return "adult"
        return "safe"

    def _get_mime_type(self, filepath: Path) -> str:
        ext = filepath.suffix.lower()
        mime_map = {
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".png": "image/png", ".gif": "image/gif",
            ".webp": "image/webp", ".bmp": "image/bmp",
            ".mp4": "video/mp4", ".webm": "video/webm",
            ".mov": "video/quicktime"
        }
        return mime_map.get(ext, "application/octet-stream")

    # ═══════════════════════════════════════════════════════════════
    # QUOTA TRACKING
    # ═══════════════════════════════════════════════════════════════

    def check_quota(self) -> Tuple[bool, int]:
        date_str, count = self.db.get_quota()
        from datetime import datetime
        import pytz
        pacific = pytz.timezone("America/Los_Angeles")
        today = datetime.now(pacific).strftime("%Y-%m-%d")
        if date_str != today:
            self.db.reset_quota()
            return True, self.DAILY_QUOTA_LIMIT
        remaining = max(0, self.DAILY_QUOTA_LIMIT - count)
        return remaining > 0, remaining

    def increment_quota(self) -> int:
        new_count = self.db.increment_quota()
        self._on_quota_used(new_count)
        return new_count

    def get_quota_status(self) -> Tuple[int, int, int]:
        date_str, count = self.db.get_quota()
        from datetime import datetime
        import pytz
        pacific = pytz.timezone("America/Los_Angeles")
        today = datetime.now(pacific).strftime("%Y-%m-%d")
        if date_str != today:
            return 0, self.DAILY_QUOTA_LIMIT, self.DAILY_QUOTA_LIMIT
        used = count
        remaining = max(0, self.DAILY_QUOTA_LIMIT - used)
        return used, self.DAILY_QUOTA_LIMIT, remaining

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
    # QUEUE SCANNING
    # ═══════════════════════════════════════════════════════════════

    def scan_queue(self) -> List[Tuple[Path, str, str]]:
        """
        Scan queue folder and subfolders.
        Returns list of (full_path, relative_path, mature_label).
        """
        valid_extensions = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".mp4", ".webm", ".mov"}
        discovered_files = []
        
        folder_tags = self.db.get_folder_tags()

        for root, _, files in os.walk(self.queue_dir):
            for file in files:
                full_path = Path(root) / file
                if full_path.suffix.lower() not in valid_extensions:
                    continue
                
                try:
                    rel_path = full_path.relative_to(self.queue_dir)
                except ValueError:
                    continue
                
                parts = rel_path.parts
                subfolder = parts[0] if len(parts) > 1 else ""
                mature_label = self._get_mature_label(subfolder, folder_tags)
                
                discovered_files.append((full_path, str(rel_path), mature_label))
                
        return discovered_files

    # ═══════════════════════════════════════════════════════════════
    # REGISTER FILES
    # ═══════════════════════════════════════════════════════════════

    def register_files(self, files: List[Tuple[Path, str, str]]) -> int:
        count = 0
        folder_tags = self.db.get_folder_tags()
        auto_apply = self.db.get_setting("auto_apply_tags", "true") == "true"

        for filepath, rel_path, mature_label in files:
            try:
                filehash = hash_file(filepath)
                if not self.db.is_file_queued(filehash):
                    parts = Path(rel_path).parts
                    subfolder = "_general" if len(parts) == 1 else parts[0]
                    raw_tags = folder_tags.get(subfolder, "")
                    
                    clean_tags = []
                    for tag in raw_tags.split(","):
                        tag = tag.strip()
                        if tag and not tag.startswith("mature:"):
                            clean_tags.append(tag)
                    
                    if auto_apply:
                        clean_tags_str = ", ".join(clean_tags)
                    else:
                        clean_tags_str = ""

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

        available, remaining = self.check_quota()
        if not available:
            self._log("WARNING", f"⚠️ Daily Gemini quota reached ({self.DAILY_QUOTA_LIMIT}/20). AI captions disabled for today.")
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
                    
                    self.increment_quota()
                    new_used, _, new_remaining = self.get_quota_status()
                    self._log("INFO", f"📊 Gemini quota: {new_used}/{self.DAILY_QUOTA_LIMIT} used ({new_remaining} remaining)")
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
    # NPF POSTING ENGINE — FIXED (indentation corrected)
    # ═══════════════════════════════════════════════════════════════

    def post_npf(self, builder: NPFBuilder, media_files: Optional[Dict[str, str]] = None) -> bool:
        """
        Post an NPF post to Tumblr with optional inline media.
        Cleans payload inline arrays to prevent API 400 / 8001 Bad Request errors.
        """
        if not self.is_ready:
            self._log("ERROR", "Publisher not ready — check API keys.")
            return False

        raw_payload = builder.build()
        
        # ── FIX: Clean image/video blocks to follow strict NPF inline spec ──
        cleaned_blocks = []
        blocks_source = raw_payload.get("blocks", []) if isinstance(raw_payload, dict) else raw_payload
        
        for block in blocks_source:
            b_type = block.get("type")
            if b_type in ("image", "video") and "media" in block:
                media_data = block["media"]
                
                # 🍏 FIX: Explicitly extract the first object from the list
                if isinstance(media_data, list) and len(media_data) > 0:
                    media_data = media_data[0]
                
                # Strip out explicit content types and clean down to raw upload token identifier
                if isinstance(media_data, dict) and "identifier" in media_data:
                    cleaned_blocks.append({
                        "type": b_type,
                        "media": {
                            "identifier": media_data["identifier"]
                        }
                    })
                    continue
            
            cleaned_blocks.append(block)

        # Re-wrap the cleaned structural array
        final_payload = {"blocks": cleaned_blocks}
        if isinstance(raw_payload, dict) and "tags" in raw_payload:
            final_payload["tags"] = raw_payload["tags"]

        self._log("INFO", f"📝 Cleaned NPF Payload fields: {json.dumps(final_payload)}")

        blog = self._clean_blog_name()
        url = f"{API_BASE}/blog/{blog}/posts"

        opened_files = []
        try:
            if media_files:
                # ── Prepare multipart parameters ─────────────────────
                data = {"json": json.dumps(final_payload)}
                files = {}
                
                for identifier, filepath in media_files.items():
                    fp = Path(filepath)
                    if not fp.is_file():
                        self._log("ERROR", f"Attached file missing: {fp}")
                        continue
                    fh = open(fp, "rb")
                    opened_files.append(fh)
                    files[identifier] = (fp.name, fh, self._get_mime_type(fp))
                
                resp = self._oauth.post(url, data=data, files=files, timeout=120)
            else:
                # ── Pure Text Fallback ────────────────────────────────
                resp = self._oauth.post(url, json=final_payload, timeout=60)

            if resp.status_code in (201, 200):
                self._log("INFO", "✅ NPF post published successfully.")
                return True
            else:
                self._log("ERROR", f"NPF post failed: HTTP {resp.status_code} — {resp.text[:200]}")
                return False
                
        except Exception as e:
            self._log("ERROR", f"NPF post failed execution: {e}")
            return False
        finally:
            for fh in opened_files:
                fh.close()

    # ═══════════════════════════════════════════════════════════════
    # LEGACY UPLOAD METHODS (for queue-based uploads)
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
    # UPLOAD ALL (Queue-based)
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
            available, remaining = self.check_quota()
            if not available:
                self._log("WARNING", f"⚠️ Daily Gemini quota reached ({self.DAILY_QUOTA_LIMIT}/20). AI captions disabled for today.")
                use_ai = False
            else:
                self._log("INFO", f"🤖 Gemini AI captions enabled ({remaining} of {self.DAILY_QUOTA_LIMIT} remaining today)")

        total = len(rows)
        self._log("INFO", f"Uploading {total} file(s) to {self.blog_name}...")
        if use_npf:
            self._log("INFO", "📦 Using NPF content block format")

        final_mature_label = mature_label
        final_mature_sub_options = mature_sub_options or []

        success = 0

        for i, row in enumerate(rows):
            if stop_flag and stop_flag():
                self._log("INFO", "Upload aborted by user.")
                break

            row_id = row[0]
            rel_path = row[1]
            stored_caption = row[2] if len(row) > 2 else ""
            stored_tags = row[3] if len(row) > 3 else ""
            stored_mature = row[4] if len(row) > 4 else "safe"

            if mature_override == "safe":
                mature_to_use = "safe"
            elif mature_override == "adult":
                mature_to_use = "adult"
            else:
                mature_to_use = stored_mature

            filepath = self._get_full_path(rel_path)
            if filepath is None:
                self._log("WARNING", f"  [skipped] {rel_path} — file not found.")
                continue

            filename = Path(rel_path).name

            img_caption = caption or stored_caption

            if use_ai and not img_caption:
                if filepath.suffix.lower() in (".mp4", ".webm", ".mov"):
                    self._log("INFO", f"  🎬 Video detected — skipping AI caption for {filename}")
                else:
                    self._log("INFO", f"  🤖 Generating caption for {filename}...")
                    img_caption = self.generate_caption(str(filepath))
                    if img_caption:
                        self._log("INFO", f"  📝 Caption: {img_caption}")
                    else:
                        self._log("WARNING", f"  ⚠️ No caption generated for {filename}")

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
                dest = self.uploaded_dir / rel_path
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(filepath), str(dest))
                self.db.mark_uploaded(rel_path)
                
                if img_caption:
                    self.db.update_caption(rel_path, img_caption)
                    self._log("INFO", f"📝 Caption saved to DB for {rel_path}")
                else:
                    self._log("WARNING", f"⚠️ No caption to save for {rel_path}")
                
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

                if mature_override == "safe":
                    mature_to_use = "safe"
                elif mature_override == "adult":
                    mature_to_use = "adult"
                else:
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
                    self.db.mark_uploaded(rel_path)
                    
                    if caption:
                        self.db.update_caption(rel_path, caption)
                        self._log("INFO", f"📝 Caption saved to DB for {rel_path}")
                    else:
                        self._log("WARNING", f"⚠️ No caption to save for {rel_path}")
                    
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