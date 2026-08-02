"""
Archiver service — download engine for Tumblr blogs.
Uses API v2 with OAuth.  NPF-first, legacy fallback.
"""

import hashlib
import json as json_module
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

import pytumblr
import requests

from core.config import get_config
from .database import ArchiverDatabase

logger = logging.getLogger(__name__)


class ArchiverService:
    """Downloads and archives media from Tumblr blogs using NPF-first extraction."""

    def __init__(self, blog_name: str, output_dir: str, db: Optional[ArchiverDatabase] = None):
        self.blog_name = blog_name
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self.images_dir = self.output_dir / "images"
        self.videos_dir = self.output_dir / "videos"
        self.text_dir = self.output_dir / "text"
        self.images_dir.mkdir(exist_ok=True)
        self.videos_dir.mkdir(exist_ok=True)
        self.text_dir.mkdir(exist_ok=True)

        self.db = db or ArchiverDatabase(self.output_dir / "downloads.db")

        self.cfg = get_config()
        self.cfg.set_blog_config_dir(str(self.output_dir))

        self.tumblr_client = None
        self._init_tumblr_client()

        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "video/mp4,video/webm,video/quicktime,image/webp,image/apng,image/*,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": f"https://{self.blog_name}.tumblr.com/",
        })

        self._progress_callback = None
        self._log_callback = None
        self.reset_counters()

    def _init_tumblr_client(self):
        if not self.cfg.has_tumblr_keys:
            logger.warning("Tumblr API keys not configured.")
            return
        try:
            self.tumblr_client = pytumblr.TumblrRestClient(
                self.cfg.tumblr_consumer_key,
                self.cfg.tumblr_consumer_secret,
                self.cfg.tumblr_oauth_token,
                self.cfg.tumblr_oauth_secret,
            )
            logger.info("Tumblr client initialized.")
        except Exception as e:
            logger.error(f"Failed to init Tumblr client: {e}")
            self.tumblr_client = None

    @property
    def is_ready(self) -> bool:
        return self.tumblr_client is not None

    def _log(self, level: str, message: str):
        log_func = getattr(logger, level.lower(), logger.info)
        log_func(message)
        if self._log_callback:
            self._log_callback(level, message)

    def get_stats(self) -> dict:
        return {
            "posts_processed": self._posts_processed,
            "text_saved": self._text_saved,
            "images_found": self._images_found,
            "images_downloaded": self._images_downloaded,
            "images_skipped": self._images_skipped,
            "videos_found": self._videos_found,
            "videos_downloaded": self._videos_downloaded,
            "videos_skipped": self._videos_skipped,
            "errors": self._errors,
        }

    def reset_counters(self):
        self._posts_processed = 0
        self._text_saved = 0
        self._images_found = 0
        self._images_downloaded = 0
        self._images_skipped = 0
        self._videos_found = 0
        self._videos_downloaded = 0
        self._videos_skipped = 0
        self._errors = 0

    # ═══════════════════════════════════════════════════════════════
    # FETCH POSTS
    # ═══════════════════════════════════════════════════════════════

    def fetch_posts(
        self, limit=1000, content_type="all", batch_size=20,
        progress_callback=None, stop_flag=None, stop_after_post_id=None,
        tags=None, date_filter=None,
    ) -> List[Dict]:
        if not self.is_ready:
            self._log("ERROR", "Tumblr client not ready.")
            return []

        self._progress_callback = progress_callback
        all_posts, offset = [], 0
        consecutive_failures = 0
        first_batch_checked = False
        consecutive_fully_processed = 0
        total_available, batch_num = 0, 0

        tag_param = None
        if tags:
            tag_list = [t.strip() for t in tags.split(",") if t.strip()]
            if tag_list:
                tag_param = tag_list[0]

        before_timestamp = None
        if date_filter and date_filter.get("from"):
            from_date = date_filter["from"]
            if isinstance(from_date, datetime):
                from_date = from_date.date()
            from_dt = datetime.combine(from_date, datetime.min.time())
            before_timestamp = int(from_dt.timestamp())

        self._log("INFO", f"{'='*60}")
        self._log("INFO", f"📥 FETCHING POSTS FROM: {self.blog_name}")
        self._log("INFO", f"   limit={limit}, content_type={content_type}, batch_size={batch_size}")
        if tag_param:
            self._log("INFO", f"   🏷 Tag filter: {tag_param}")
        if date_filter:
            if date_filter.get("from"):
                self._log("INFO", f"   📅 From: {date_filter['from']}")
            if date_filter.get("to"):
                self._log("INFO", f"   📅 To: {date_filter['to']}")
        self._log("INFO", f"   Output: {self.output_dir}")
        db_status = self.db.get_status()
        self._log("INFO", f"   Database: {db_status['total_images']} images, {db_status['total_videos']} videos from {db_status['total_processed']} posts")
        self._log("INFO", f"{'='*60}")

        while len(all_posts) < limit:
            if stop_flag and stop_flag():
                self._log("INFO", "⏹ Fetch aborted by user")
                break

            batch_num += 1
            try:
                kwargs = {"limit": min(batch_size, 20), "offset": offset, "npf": True, "filter": "raw"}
                if tag_param:
                    kwargs["tag"] = tag_param
                if before_timestamp:
                    kwargs["before"] = before_timestamp

                if content_type == "photo":
                    response = self.tumblr_client.posts(self.blog_name, type="photo", **kwargs)
                elif content_type == "video":
                    response = self.tumblr_client.posts(self.blog_name, type="video", **kwargs)
                else:
                    response = self.tumblr_client.posts(self.blog_name, **kwargs)
                consecutive_failures = 0
            except Exception as e:
                consecutive_failures += 1
                self._log("ERROR", f"API error: {e}")
                if consecutive_failures >= 3:
                    break
                time.sleep(5)
                continue

            posts = response.get("posts", [])
            total_available = response.get("total_posts", 0)
            if not posts:
                break

            if not first_batch_checked:
                first_batch_checked = True
                newest_id = str(posts[0].get("id", ""))
                if not tag_param and not before_timestamp and self.db.is_post_processed(newest_id):
                    self._log("INFO", "✅ Smart Scan: nothing new!")
                    break
                self._log("INFO", f"🆕 New content! Total available: {total_available}")

            batch_photos = [p for p in posts if p.get("type") == "photo"]
            batch_videos = [p for p in posts if p.get("type") == "video"]
            batch_text = [p for p in posts if p.get("type") not in ("photo", "video")]
            self._log("INFO", f"── Batch {batch_num}: {len(batch_photos)} photos, {len(batch_videos)} videos, {len(batch_text)} text")

            # ── Debug hook: monitor batch ───────────────────────
            if hasattr(self, '_debug_monitor_batch') and self._debug_monitor_batch:
                self._debug_monitor_batch(batch_num, len(batch_photos), len(batch_videos), len(batch_text))

            if stop_after_post_id:
                new_unprocessed = []
                for p in posts:
                    if str(p.get("id")) == stop_after_post_id:
                        break
                    if not self.db.is_post_processed(str(p.get("id"))):
                        new_unprocessed.append(p)
                all_posts.extend(new_unprocessed)
                break

            new_posts = [p for p in posts if not self.db.is_post_processed(str(p.get("id", "")))]

            if content_type == "video":
                new_posts = [p for p in new_posts if p.get("type") == "video"]
            elif content_type == "photo":
                new_posts = [p for p in new_posts if p.get("type") == "photo"]

            if new_posts:
                all_posts.extend(new_posts)
                consecutive_fully_processed = 0
                self._log("INFO", f"   ✅ Added {len(new_posts)} posts (total: {len(all_posts)})")
            else:
                consecutive_fully_processed += 1
                if consecutive_fully_processed >= 2 and not tag_param:
                    self._log("INFO", "🛑 Two fully-processed batches — stopping")
                    break

            if progress_callback:
                progress_callback(len(all_posts), limit)
            if offset + len(posts) >= total_available:
                break
            offset += len(posts)
            time.sleep(0.5)

        self._log("INFO", f"Fetch complete. {len(all_posts)} new posts to process.")
        return all_posts[:limit]

    # ═══════════════════════════════════════════════════════════════
    # TEXT SAVING  (NPF-first, legacy fallback)
    # ═══════════════════════════════════════════════════════════════

    def save_post_text(self, post: Dict, post_id: str) -> bool:
        c = self.db.conn.cursor()
        c.execute("SELECT 1 FROM post_text WHERE post_id = ?", (post_id,))
        if c.fetchone():
            return False

        title = body = caption = tags = ""
        post_type = post.get("type", "unknown")
        post_date = post.get("date", "")

        # ── NPF text extraction ──────────────────────────────────
        content = post.get("content", [])
        text_parts = []
        if content:
            for block in content:
                if block.get("type") == "text":
                    t = block.get("text", "")
                    if t:
                        text_parts.append(t)
            if text_parts:
                body = "\n\n".join(text_parts)

        # ── Legacy fallback ──────────────────────────────────────
        if not body:
            body = post.get("body", "")
        caption = post.get("caption", "")

        if "tags" in post and isinstance(post["tags"], list):
            tags = ", ".join(post["tags"])

        if not (title or body or caption or tags):
            return False

        post_url = post.get("post_url", f"https://{self.blog_name}.tumblr.com/post/{post_id}")
        self.db.save_post_text(post_id, title, body, caption, tags, post_url, post_date)

        text_file = self.text_dir / f"{post_id}.txt"
        try:
            with open(text_file, "w", encoding="utf-8") as f:
                f.write(f"Post ID: {post_id}\n")
                f.write(f"URL: {post_url}\n")
                f.write(f"Type: {post_type}\n")
                if post_date:
                    f.write(f"Posted: {post_date}\n")
                f.write(f"{'=' * 70}\n\n")
                if title:
                    f.write(f"TITLE:\n{title}\n\n")
                if body:
                    clean = re.sub(r"\n\s*\n", "\n\n", re.sub(r"<[^>]+>", "", body))
                    f.write(f"BODY:\n{clean}\n\n")
                if caption:
                    clean = re.sub(r"\n\s*\n", "\n\n", re.sub(r"<[^>]+>", "", caption))
                    f.write(f"CAPTION:\n{clean}\n\n")
                if tags:
                    f.write(f"TAGS:\n{tags}\n")

            self._log("INFO", f"   💾 Text saved: {text_file.name}")
            return True
        except Exception as e:
            self._log("ERROR", f"   ❌ Error saving text: {e}")
            return False

    # ═══════════════════════════════════════════════════════════════
    # MEDIA EXTRACTION  (NPF-first, legacy fallback)
    # ═══════════════════════════════════════════════════════════════

    def extract_media(self, post: Dict) -> Tuple[List[str], List[str]]:
        images, videos = [], []

        # ── 1. NPF content blocks ────────────────────────────────
        content = post.get("content", [])
        if content:
            for block in content:
                btype = block.get("type")

                # --- Image blocks ---
                if btype == "image":
                    media = block.get("media", [])
                    if isinstance(media, list) and media:
                        url = media[0].get("url", "")
                        if url and "tumblr.com" in url and url not in images:
                            images.append(url)
                    elif isinstance(media, dict):
                        url = media.get("url", "")
                        if url and "tumblr.com" in url and url not in images:
                            images.append(url)

                # --- Video blocks ---
                elif btype == "video":
                    # 1. Block-level url (native Tumblr video)
                    video_url = block.get("url", "")
                    if video_url and "tumblr.com" in video_url and video_url not in videos:
                        videos.append(video_url)

                    # 2. Nested media.url (dict format)
                    media = block.get("media", {})
                    if isinstance(media, dict):
                        url = media.get("url", "")
                        if url and "tumblr.com" in url and url not in videos:
                            videos.append(url)

                    # 3. Nested media[0].url (list format)
                    if isinstance(media, list) and media:
                        url = media[0].get("url", "")
                        if url and "tumblr.com" in url and url not in videos:
                            videos.append(url)

                    # 4. Poster thumbnails — save as images
                    poster = block.get("poster", [])
                    if isinstance(poster, list):
                        for p in poster:
                            poster_url = p.get("url", "")
                            if poster_url and "tumblr.com" in poster_url and poster_url not in images:
                                images.append(poster_url)

                    # 5. embed_html fallback (external videos)
                    if not videos:
                        embed = block.get("embed_html", "")
                        if embed:
                            for m in re.findall(r'src=["\']([^"\']+\.mp4[^"\']*)["\']', embed, re.IGNORECASE):
                                if "tumblr.com" in m and m not in videos:
                                    videos.append(m)

        # ── 2. Legacy extraction (fallback for pre-NPF posts) ────
        if not images and not videos:
            # Photos array
            if isinstance(post.get("photos"), list):
                for photo in post["photos"]:
                    if isinstance(photo, dict):
                        orig = photo.get("original_size", {})
                        if isinstance(orig, dict) and orig.get("url"):
                            images.append(orig["url"])
                        elif isinstance(photo.get("alt_sizes"), list):
                            alts = sorted(
                                [s for s in photo["alt_sizes"] if isinstance(s, dict)],
                                key=lambda x: x.get("width", 0) * x.get("height", 0), reverse=True,
                            )
                            for s in alts:
                                if s.get("url"):
                                    images.append(s["url"])
                                    break

            # Legacy video fields
            if post.get("type") == "video":
                video_url = post.get("video_url")
                if video_url:
                    videos.append(video_url)
                player = post.get("player", [])
                if isinstance(player, list):
                    for p in player:
                        if isinstance(p, dict) and p.get("embed_code"):
                            for m in re.findall(r'src=["\']([^"\']+\.mp4[^"\']*)["\']', p["embed_code"], re.IGNORECASE):
                                if "tumblr.com" in m:
                                    videos.append(m)

            # HTML scan
            all_html = ""
            for field in ["body", "caption", "description", "text", "answer", "question"]:
                content = post.get(field, "")
                if isinstance(content, list):
                    content = " ".join(str(c) for c in content)
                elif not isinstance(content, str):
                    content = str(content)
                if content:
                    all_html += content + " "

            trail = post.get("trail", [])
            if isinstance(trail, list):
                for t in trail:
                    if isinstance(t, dict):
                        for field in ["body", "caption", "content"]:
                            content = t.get(field, "")
                            if isinstance(content, list):
                                content = " ".join(str(c) for c in content)
                            elif not isinstance(content, str):
                                content = str(content)
                            if content:
                                all_html += content + " "

            # Images from HTML
            for pat in [
                r'<img[^>]+src=["\']([^"\']+)["\']',
                r'src=["\']([^"\']+\.(?:jpg|jpeg|png|gif|webp)[^"\']*)["\']',
                r'data-orig-src=["\']([^"\']+)["\']',
                r'data-src=["\']([^"\']+)["\']',
                r'<figure[^>]+data-orig-src=["\']([^"\']+)["\']',
            ]:
                for m in re.findall(pat, all_html, re.IGNORECASE):
                    if "media.tumblr.com" in m or "static.tumblr.com" in m:
                        images.append(m)

            # Videos from HTML
            for pat in [
                r'<source[^>]+src=["\']([^"\']+\.mp4[^"\']*)["\']',
                r'<video[^>]+src=["\']([^"\']+\.mp4[^"\']*)["\']',
                r'https://va\.media\.tumblr\.com/[^"\'<>\s]+\.mp4',
                r'https://[^"\'<>\s]*media\.tumblr\.com/[^"\'<>\s]+\.(?:mp4|mov)',
            ]:
                for m in re.findall(pat, all_html, re.IGNORECASE):
                    if "tumblr.com" in m:
                        videos.append(m)

            # data-npf JSON (last resort)
            for npf_match in re.findall(r"data-npf='({[^']+})'", all_html):
                try:
                    npf_data = json_module.loads(npf_match)
                    npf_url = npf_data.get("url", "")
                    media = npf_data.get("media", {})
                    media_url = media.get("url", "") if isinstance(media, dict) else ""
                    for url in [npf_url, media_url]:
                        if url and "tumblr.com" in url and url not in videos:
                            videos.append(url)
                except Exception:
                    pass

        # ── Final dedup ──────────────────────────────────────────
        return list(dict.fromkeys(images)), list(dict.fromkeys(videos))

    # ═══════════════════════════════════════════════════════════════
    # DOWNLOAD IMAGE
    # ═══════════════════════════════════════════════════════════════

    def download_image(self, img_url: str, post_id: str, img_number: int = 1, post_url: str = None) -> Optional[dict]:
        original_filename = Path(urlparse(img_url).path).name or img_url[-40:]

        if self.db.is_image_downloaded(img_url):
            self._log("INFO", f"      ⏭ Image #{img_number}: already downloaded — {original_filename}")
            self._images_skipped += 1
            return None

        self._log("INFO", f"      📥 Downloading image #{img_number}: {original_filename}")

        response = self._request_with_retry(img_url, timeout=30)
        if response is None or response.status_code != 200:
            self._log("ERROR", f"      ❌ Image #{img_number}: HTTP error — {original_filename}")
            self.db.record_failed_download(post_id, img_url, "HTTP error", "image")
            self._errors += 1
            return None

        content = response.content
        if len(content) < 100:
            self._log("WARNING", f"      ⚠ Image #{img_number}: too small ({len(content)} bytes) — {original_filename}")
            return None

        content_hash = self._hash_bytes(content)
        existing = self.db.is_duplicate_by_hash(content_hash, "image")
        if existing:
            self._log("INFO", f"      ⏭ Image #{img_number}: duplicate of {existing} — {original_filename}")
            self._images_skipped += 1
            return None

        ext = Path(urlparse(img_url).path).suffix.lower()
        if ext not in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
            ct = response.headers.get("content-type", "")
            ext = ".jpg" if "jpeg" in ct else ".png" if "png" in ct else ".gif" if "gif" in ct else ".webp" if "webp" in ct else ".jpg"

        filename = f"{post_id}_{img_number}_{datetime.now().strftime('%Y%m%d_%H%M%S')}{ext}"
        filepath = self.images_dir / filename

        with open(filepath, "wb") as f:
            f.write(content)

        is_valid, width, height = self._validate_image(filepath)
        if not is_valid:
            self._log("WARNING", f"      ⚠ Image #{img_number}: validation failed — {original_filename}")
            filepath.unlink()
            self._errors += 1
            return None

        self.db.record_download(
            post_id, img_url, filename, len(content), content_hash,
            "image", width, height, post_url=post_url,
            original_filename=original_filename,
        )
        size_kb = len(content) / 1024
        self._log("INFO", f"      ✅ Image #{img_number}: {filename} ({size_kb:.1f} KB, {width}x{height}) — orig: {original_filename}")
        self._images_downloaded += 1
        return {"post_id": post_id, "url": img_url, "filename": filename, "size": len(content), "type": "image"}

    # ═══════════════════════════════════════════════════════════════
    # DOWNLOAD VIDEO
    # ═══════════════════════════════════════════════════════════════

    def download_video(self, vid_url: str, post_id: str, vid_number: int = 1, post_url: str = None) -> Optional[dict]:
        original_filename = Path(urlparse(vid_url).path).name or vid_url[-40:]

        if self.db.is_video_downloaded(vid_url):
            self._log("INFO", f"      ⏭ Video #{vid_number}: already downloaded — {original_filename}")
            self._videos_skipped += 1
            return None

        self._log("INFO", f"      📥 Downloading video #{vid_number}: {original_filename}")

        clean_url = vid_url.split("?")[0] if "?" in vid_url else vid_url
        response = self._request_with_retry(clean_url, timeout=120, stream=True)
        if response is None or response.status_code != 200:
            self._log("ERROR", f"      ❌ Video #{vid_number}: HTTP error — {original_filename}")
            self._errors += 1
            return None

        ext = Path(urlparse(clean_url).path).suffix.lower()
        if ext not in (".mp4", ".webm", ".mov"):
            ext = ".mp4"

        filename = f"{post_id}_video_{vid_number}_{datetime.now().strftime('%Y%m%d_%H%M%S')}{ext}"
        filepath = self.videos_dir / filename

        file_size = 0
        with open(filepath, "wb") as f:
            for chunk in response.iter_content(chunk_size=65536):
                if chunk:
                    f.write(chunk)
                    file_size += len(chunk)

        if file_size < 1000:
            self._log("WARNING", f"      ⚠ Video #{vid_number}: too small ({file_size} bytes) — {original_filename}")
            filepath.unlink()
            self._errors += 1
            return None

        content_hash = self._hash_file(filepath)
        if self.db.is_duplicate_by_hash(content_hash, "video"):
            self._log("INFO", f"      ⏭ Video #{vid_number}: duplicate hash — {original_filename}")
            filepath.unlink()
            self._videos_skipped += 1
            return None

        self.db.record_download(
            post_id, vid_url, filename, file_size, content_hash,
            "video", post_url=post_url, original_filename=original_filename,
        )
        size_mb = file_size / 1024 / 1024
        self._log("INFO", f"      ✅ Video #{vid_number}: {filename} ({size_mb:.1f} MB) — orig: {original_filename}")
        self._videos_downloaded += 1
        return {"post_id": post_id, "url": vid_url, "filename": filename, "size": file_size, "type": "video"}

    # ═══════════════════════════════════════════════════════════════
    # PARALLEL DOWNLOADS
    # ═══════════════════════════════════════════════════════════════

    def download_media_parallel(self, image_urls, video_urls, post_id, parallel_count=4, stop_flag=None, post_url=None):
        tasks = [(url, "image", i+1) for i, url in enumerate(image_urls)]
        tasks += [(url, "video", j+1) for j, url in enumerate(video_urls)]
        if not tasks:
            return 0, 0

        parallel_count = max(1, min(parallel_count, len(tasks), 8))
        img_dl = vid_dl = 0

        with ThreadPoolExecutor(max_workers=parallel_count) as executor:
            future_map = {}
            for url, media_type, num in tasks:
                if stop_flag and stop_flag():
                    break
                future = executor.submit(
                    self.download_image if media_type == "image" else self.download_video,
                    url, post_id, num, post_url
                )
                future_map[future] = media_type

            for future in as_completed(future_map):
                if stop_flag and stop_flag():
                    for f in future_map:
                        f.cancel()
                    break
                try:
                    result = future.result(timeout=300)
                    if result:
                        if future_map[future] == "image":
                            img_dl += 1
                        else:
                            vid_dl += 1
                except Exception:
                    self._errors += 1

        return img_dl, vid_dl

    # ═══════════════════════════════════════════════════════════════
    # POST PROCESSING
    # ═══════════════════════════════════════════════════════════════

    def process_post(self, post: Dict, post_id: str, parallel_count: int = 1, stop_flag=None) -> Tuple[int, int]:
        post_type = post.get("type", "unknown")
        post_url = post.get("post_url", f"https://{self.blog_name}.tumblr.com/post/{post_id}")
        post_date = post.get("date", "")

        self._log("INFO", f"   📌 Post {post_id} (type: {post_type})")
        if post.get("note_count"):
            self._log("INFO", f"      Notes: {post.get('note_count')}")

        text_saved = self.save_post_text(post, post_id)
        if text_saved:
            self._text_saved += 1

        image_urls, video_urls = self.extract_media(post)
        self._log("INFO", f"      📷 {len(image_urls)} images, 🎥 {len(video_urls)} videos")

        # ── Debug hook: monitor post ────────────────────────────
        if hasattr(self, '_debug_monitor_post') and self._debug_monitor_post:
            self._debug_monitor_post(post, post_id, len(image_urls), len(video_urls))

        if not image_urls and not video_urls:
            self.db.record_post_processed(post_id, post_type=post_type, post_date=post_date)
            self._posts_processed += 1
            return 0, 0

        self._images_found += len(image_urls)
        self._videos_found += len(video_urls)

        if parallel_count > 1 and (len(image_urls) + len(video_urls)) > 1:
            img_dl, vid_dl = self.download_media_parallel(image_urls, video_urls, post_id, parallel_count, stop_flag, post_url)
        else:
            img_dl = vid_dl = 0
            for j, url in enumerate(image_urls):
                if stop_flag and stop_flag():
                    break
                if self.download_image(url, post_id, j+1, post_url):
                    img_dl += 1
                time.sleep(0.5)
            for j, url in enumerate(video_urls):
                if stop_flag and stop_flag():
                    break
                if self.download_video(url, post_id, j+1, post_url):
                    vid_dl += 1
                time.sleep(1)

        self.db.record_post_processed(
            post_id, bool(image_urls), bool(video_urls),
            len(image_urls), len(video_urls), post_type,
            post_date=post_date,
        )
        self._posts_processed += 1
        return img_dl, vid_dl

    def process_specific_post(self, post_id: str) -> Tuple[int, int]:
        if not self.is_ready:
            return 0, 0
        try:
            response = self.tumblr_client.posts(self.blog_name, id=post_id, npf=True)
            posts = response.get("posts", [])
            if posts:
                return self.process_post(posts[0], post_id, parallel_count=1)
        except Exception as e:
            self._log("ERROR", f"Error fetching post {post_id}: {e}")
        self._posts_processed += 1
        return 0, 0

    # ═══════════════════════════════════════════════════════════════
    # REBUILD
    # ═══════════════════════════════════════════════════════════════

    def rebuild_database(self, progress_callback=None, stop_flag=None):
        self._log("INFO", "🔨 Rebuilding database...")
        c = self.db.conn.cursor()
        for table in ["downloaded_images", "downloaded_videos", "post_text", "processed_posts", "failed_downloads"]:
            c.execute(f"DELETE FROM {table}")
        self.db.conn.commit()

        files_to_scan = []
        if self.images_dir.exists():
            files_to_scan.extend((f, "image") for f in sorted(self.images_dir.iterdir())
                                if f.is_file() and f.suffix.lower() in (".jpg", ".jpeg", ".png", ".gif", ".webp"))
        if self.videos_dir.exists():
            files_to_scan.extend((f, "video") for f in sorted(self.videos_dir.iterdir())
                                if f.is_file() and f.suffix.lower() in (".mp4", ".webm", ".mov"))

        image_count = video_count = errors = 0
        total = len(files_to_scan)

        for idx, (fp, media_type) in enumerate(files_to_scan):
            if stop_flag and stop_flag():
                break
            if progress_callback:
                progress_callback(idx+1, total)
            try:
                post_id = fp.stem.split("_")[0]
                file_size = fp.stat().st_size
                content_hash = self._hash_file(fp)
                width = height = None
                if media_type == "image":
                    is_valid, w, h = self._validate_image(fp)
                    if is_valid:
                        width, height = w, h
                self.db.record_download(
                    post_id=post_id, media_url=f"rebuilt://{fp.name}", filename=fp.name,
                    file_size=file_size, content_hash=content_hash, media_type=media_type,
                    width=width, height=height,
                )
                if media_type == "image":
                    image_count += 1
                else:
                    video_count += 1
            except Exception:
                errors += 1

        self.db.clear_processed_posts()
        self._log("INFO", f"Rebuild complete. Images: {image_count}, Videos: {video_count}")

    # ═══════════════════════════════════════════════════════════════
    # UTILITIES
    # ═══════════════════════════════════════════════════════════════

    @staticmethod
    def _hash_bytes(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    @staticmethod
    def _hash_file(filepath: Path) -> str:
        h = hashlib.sha256()
        with open(filepath, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()

    @staticmethod
    def _validate_image(filepath: Path) -> Tuple[bool, Optional[int], Optional[int]]:
        from PIL import Image
        if not filepath.exists() or filepath.stat().st_size < 100:
            return False, None, None
        try:
            with Image.open(filepath) as img:
                img.verify()
            with Image.open(filepath) as img:
                w, h = img.size
                return (w >= 50 and h >= 50), w, h
        except Exception:
            return False, None, None

    def _request_with_retry(self, url: str, max_attempts=4, stream=False, **kwargs):
        for attempt in range(max_attempts):
            try:
                resp = self.session.get(url, stream=stream, **kwargs)
                if resp.status_code == 200:
                    return resp
                if resp.status_code == 429 or resp.status_code >= 500:
                    time.sleep(2 ** attempt)
                    continue
                return resp
            except requests.RequestException:
                time.sleep(2 ** attempt)
        return None

    def close(self):
        self.session.close()
        self.db.close()