"""
Archiver service — download engine for Tumblr blogs.
Uses API v2 with OAuth. Pure logic, no PySide6 dependency.
"""

import hashlib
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
from core.database import Database

logger = logging.getLogger(__name__)


class ArchiverService:
    """Downloads and archives media from Tumblr blogs using API v2."""

    def __init__(self, blog_name: str, output_dir: str, db: Optional[Database] = None):
        self.blog_name = blog_name
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Subdirectories
        self.images_dir = self.output_dir / "images"
        self.videos_dir = self.output_dir / "videos"
        self.text_dir = self.output_dir / "text"
        self.images_dir.mkdir(exist_ok=True)
        self.videos_dir.mkdir(exist_ok=True)
        self.text_dir.mkdir(exist_ok=True)

        # Database
        self.db = db or Database(self.output_dir / "downloads.db")
        self.db.init_tables()

        # Config
        self.cfg = get_config()

        # Switch config to this blog's directory
        self.cfg.set_blog_config_dir(str(self.output_dir))

        # Tumblr client
        self.tumblr_client = None
        self._init_tumblr_client()

        # HTTP session
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "video/mp4,video/webm,image/webp,image/apng,image/*,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": f"https://{self.blog_name}.tumblr.com/",
        })

        # Progress callback (set by worker)
        self._progress_callback = None

        # Counters
        self.reset_counters()

    def _init_tumblr_client(self):
        """Initialize the Tumblr API v2 client."""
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
    # FETCH POSTS (API v2 with Smart Scan)
    # ═══════════════════════════════════════════════════════════════

    def fetch_posts(
        self,
        limit: int = 1000,
        content_type: str = "all",
        batch_size: int = 20,
        progress_callback=None,
        stop_flag=None,
        stop_after_post_id: str = None,
    ) -> List[Dict]:
        """
        Fetch unprocessed posts from Tumblr API v2.
        Smart scan: checks newest post first, stops instantly if nothing new.
        """
        if not self.is_ready:
            logger.error("Tumblr client not ready. Check API keys in Settings.")
            return []

        self._progress_callback = progress_callback
        all_posts = []
        offset = 0
        consecutive_failures = 0
        first_batch_checked = False
        consecutive_fully_processed = 0
        total_available = 0
        batch_num = 0

        logger.info(f"Fetching posts from {self.blog_name} (API v2)...")

        while len(all_posts) < limit:
            if stop_flag and stop_flag():
                logger.info("Fetch aborted by user")
                break

            batch_num += 1

            try:
                kwargs = {"limit": min(batch_size, 20), "offset": offset, "filter": "raw"}
                if content_type == "photo":
                    response = self.tumblr_client.posts(self.blog_name, type="photo", **kwargs)
                elif content_type == "video":
                    response = self.tumblr_client.posts(self.blog_name, type="video", **kwargs)
                else:
                    response = self.tumblr_client.posts(self.blog_name, **kwargs)

                consecutive_failures = 0

            except Exception as e:
                consecutive_failures += 1
                logger.error(f"API error: {e}")
                if consecutive_failures >= 3:
                    logger.error("Too many consecutive failures")
                    break
                time.sleep(5)
                continue

            posts = response.get("posts", [])
            total_available = response.get("total_posts", 0)

            if not posts:
                logger.info("No more posts available")
                break

            # ── Smart Scan (first batch only) ────────────────────
            if not first_batch_checked:
                first_batch_checked = True
                newest_post_id = str(posts[0].get("id", ""))
                if self.db.is_post_processed(newest_post_id):
                    logger.info(f"✅ Smart scan: newest post {newest_post_id} already processed. Nothing new!")
                    break
                else:
                    logger.info(f"🆕 New content detected! Total available: {total_available}")

            # ── Count post types in this batch ───────────────────
            photo_count = sum(1 for p in posts if p.get("type") == "photo")
            video_count = sum(1 for p in posts if p.get("type") == "video")
            text_count = sum(1 for p in posts if p.get("type") not in ("photo", "video"))
            logger.info(f"Fetching batch {batch_num}... ({photo_count} photos, {video_count} videos, {text_count} text)")

            # ── Smart Resume ─────────────────────────────────────
            if stop_after_post_id:
                new_unprocessed = []
                for p in posts:
                    pid = str(p.get("id", ""))
                    if pid == stop_after_post_id:
                        logger.info(f"🛑 Smart resume: reached last-seen post {stop_after_post_id}.")
                        break
                    if not self.db.is_post_processed(pid):
                        new_unprocessed.append(p)
                all_posts.extend(new_unprocessed)
                logger.info(f"Added {len(new_unprocessed)} new posts. Stopping fetch.")
                if progress_callback:
                    progress_callback(len(all_posts), limit)
                break

            # ── Filter to unprocessed posts ──────────────────────
            new_posts = [p for p in posts if not self.db.is_post_processed(str(p.get("id", "")))]

            # Text-only post detection
            text_only = [p for p in new_posts if p.get("type") not in ("photo", "video")]
            if text_only:
                logger.info(f"  {len(text_only)} text-only post(s) in this batch")

            if content_type == "video":
                new_posts = [p for p in new_posts if p.get("type") == "video"]
            elif content_type == "photo":
                new_posts = [p for p in new_posts if p.get("type") == "photo"]

            if new_posts:
                all_posts.extend(new_posts)
                consecutive_fully_processed = 0
                logger.info(f"Added {len(new_posts)} new posts (total: {len(all_posts)}/{limit})")
            else:
                consecutive_fully_processed += 1
                logger.info(f"All {len(posts)} posts in this batch already processed")
                if consecutive_fully_processed >= 2:
                    logger.info("🛑 Two consecutive fully-processed batches. Stopping fetch.")
                    break

            if progress_callback:
                progress_callback(len(all_posts), limit)

            if offset + len(posts) >= total_available:
                logger.info("Reached end of available posts")
                break

            offset += len(posts)
            time.sleep(0.5)

        logger.info(f"Total new posts to process: {len(all_posts)}")
        return all_posts[:limit]

    # ═══════════════════════════════════════════════════════════════
    # TEXT SAVING
    # ═══════════════════════════════════════════════════════════════

    def save_post_text(self, post: Dict, post_id: str) -> bool:
        """Extract and save text content from a post."""
        title = body = caption = tags = ""
        post_type = post.get("type", "unknown")

        caption = post.get("caption", "")
        if post_type == "text":
            title = post.get("title", "")
            body = post.get("body", "")

        if "tags" in post and isinstance(post["tags"], list):
            tags = ", ".join(post["tags"])

        if not (title or body or caption or tags):
            return False

        post_url = post.get("post_url", f"https://{self.blog_name}.tumblr.com/post/{post_id}")
        self.db.save_post_text(post_id, title, body, caption, tags, post_url)

        text_file = self.text_dir / f"{post_id}.txt"
        try:
            with open(text_file, "w", encoding="utf-8") as f:
                f.write(f"Post ID: {post_id}\nURL: {post_url}\nType: {post_type}\n{'=' * 70}\n\n")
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
            logger.info(f"💾 Saved text: {text_file.name}")
            return True
        except Exception as e:
            logger.error(f"Error saving text file: {e}")
            return False

    # ═══════════════════════════════════════════════════════════════
    # MEDIA EXTRACTION
    # ═══════════════════════════════════════════════════════════════

    def extract_media(self, post: Dict) -> Tuple[List[str], List[str]]:
        """Extract image and video URLs from a post."""
        images, videos = [], []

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
                            key=lambda x: x.get("width", 0) * x.get("height", 0),
                            reverse=True,
                        )
                        for s in alts:
                            if s.get("url"):
                                images.append(s["url"])
                                break

        # Video posts
        if post.get("type") == "video":
            video_url = post.get("video_url")
            if video_url:
                videos.append(video_url)
            # Also check player embed for other formats
            player = post.get("player", [])
            if isinstance(player, list):
                for p in player:
                    if isinstance(p, dict) and p.get("embed_code"):
                        embed = p["embed_code"]
                        for m in re.findall(r'src=["\']([^"\']+\.mp4[^"\']*)["\']', embed, re.IGNORECASE):
                            if "tumblr.com" in m:
                                videos.append(m)

        # Inline images in caption/body
        caption = post.get("caption", "") or post.get("body", "")
        if caption:
            for pat in [
                r'<img[^>]+src=["\']([^"\']+)["\']',
                r'src=["\']([^"\']+\.(?:jpg|jpeg|png|gif|webp)[^"\']*)["\']',
            ]:
                for m in re.findall(pat, caption, re.IGNORECASE):
                    if "media.tumblr.com" in m:
                        images.append(m)

        # Deduplicate
        return list(dict.fromkeys(images)), list(dict.fromkeys(videos))

    # ═══════════════════════════════════════════════════════════════
    # DOWNLOAD IMAGE
    # ═══════════════════════════════════════════════════════════════

    def download_image(self, img_url: str, post_id: str, img_number: int = 1, post_url: str = None) -> Optional[dict]:
        """Download a single image with dedup and validation."""
        if self.db.is_image_downloaded(img_url):
            logger.info(f"⏭️  Already downloaded: {img_url[:80]}")
            self._images_skipped += 1
            return None

        response = self._request_with_retry(img_url, timeout=30)
        if response is None or response.status_code != 200:
            self.db.record_failed_download(post_id, img_url, "HTTP error", "image")
            self._errors += 1
            return None

        content = response.content
        if len(content) < 100:
            return None

        content_hash = self._hash_bytes(content)
        existing = self.db.is_duplicate_by_hash(content_hash, "image")
        if existing:
            logger.info(f"⏭️  Duplicate image: {existing}")
            self._images_skipped += 1
            return None

        ext = Path(urlparse(img_url).path).suffix.lower()
        if ext not in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
            ct = response.headers.get("content-type", "")
            ext = (
                ".jpg" if "jpeg" in ct or "jpg" in ct
                else ".png" if "png" in ct
                else ".gif" if "gif" in ct
                else ".webp" if "webp" in ct
                else ".jpg"
            )

        filename = f"{post_id}_{img_number}_{datetime.now().strftime('%Y%m%d_%H%M%S')}{ext}"
        filepath = self.images_dir / filename

        with open(filepath, "wb") as f:
            f.write(content)

        is_valid, width, height = self._validate_image(filepath)
        if not is_valid:
            logger.warning(f"Invalid image: {filename}")
            filepath.unlink()
            self._errors += 1
            return None

        self.db.record_download(
            post_id, img_url, filename, len(content), content_hash,
            "image", width, height, post_url=post_url,
        )
        logger.info(f"✅ Image: {filename} ({len(content):,} bytes, {width}x{height})")
        self._images_downloaded += 1
        return {"post_id": post_id, "url": img_url, "filename": filename, "size": len(content), "type": "image"}

    # ═══════════════════════════════════════════════════════════════
    # DOWNLOAD VIDEO
    # ═══════════════════════════════════════════════════════════════

    def download_video(self, vid_url: str, post_id: str, vid_number: int = 1, post_url: str = None) -> Optional[dict]:
        """Download a single video (streamed to disk)."""
        if self.db.is_video_downloaded(vid_url):
            self._videos_skipped += 1
            return None

        clean_url = vid_url.split("?")[0] if "?" in vid_url else vid_url
        response = self._request_with_retry(clean_url, timeout=120, stream=True)
        if response is None or response.status_code != 200:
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
            filepath.unlink()
            self._errors += 1
            return None

        content_hash = self._hash_file(filepath)
        if self.db.is_duplicate_by_hash(content_hash, "video"):
            filepath.unlink()
            self._videos_skipped += 1
            return None

        self.db.record_download(
            post_id, vid_url, filename, file_size, content_hash,
            "video", post_url=post_url,
        )
        logger.info(f"✅ Video: {filename} ({file_size:,} bytes)")
        self._videos_downloaded += 1
        return {"post_id": post_id, "url": vid_url, "filename": filename, "size": file_size, "type": "video"}

    # ═══════════════════════════════════════════════════════════════
    # PARALLEL DOWNLOADS
    # ═══════════════════════════════════════════════════════════════

    def download_media_parallel(
        self, image_urls, video_urls, post_id, parallel_count=4, stop_flag=None, post_url=None
    ) -> Tuple[int, int]:
        """Download multiple files in parallel."""
        tasks = [(url, "image", i + 1) for i, url in enumerate(image_urls)]
        tasks += [(url, "video", j + 1) for j, url in enumerate(video_urls)]

        if not tasks:
            return 0, 0

        parallel_count = max(1, min(parallel_count, len(tasks), 8))
        logger.info(f"⏳ Downloading {len(tasks)} files with {parallel_count} parallel workers...")

        img_dl = vid_dl = 0

        with ThreadPoolExecutor(max_workers=parallel_count) as executor:
            future_map = {}
            for url, media_type, num in tasks:
                if stop_flag and stop_flag():
                    break
                if media_type == "image":
                    future = executor.submit(self.download_image, url, post_id, num, post_url)
                else:
                    future = executor.submit(self.download_video, url, post_id, num, post_url)
                future_map[future] = media_type

            for future in as_completed(future_map):
                if stop_flag and stop_flag():
                    for f in future_map:
                        f.cancel()
                    break
                media_type = future_map[future]
                try:
                    result = future.result(timeout=300)
                    if result:
                        if media_type == "image":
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
        """Process a single post: save text, extract & download media."""
        post_url = post.get("post_url", f"https://{self.blog_name}.tumblr.com/post/{post_id}")

        # Save text first
        if self.save_post_text(post, post_id):
            self._text_saved += 1

        # Extract media
        image_urls, video_urls = self.extract_media(post)

        if not image_urls and not video_urls:
            self.db.record_post_processed(post_id, post_type=post.get("type", "unknown"))
            self._posts_processed += 1
            return 0, 0

        self._images_found += len(image_urls)
        self._videos_found += len(video_urls)

        if parallel_count > 1 and (len(image_urls) + len(video_urls)) > 1:
            img_dl, vid_dl = self.download_media_parallel(
                image_urls, video_urls, post_id, parallel_count, stop_flag, post_url
            )
        else:
            img_dl = vid_dl = 0
            for j, url in enumerate(image_urls):
                if stop_flag and stop_flag():
                    break
                if self.download_image(url, post_id, j + 1, post_url):
                    img_dl += 1
                time.sleep(0.5)
            for j, url in enumerate(video_urls):
                if stop_flag and stop_flag():
                    break
                if self.download_video(url, post_id, j + 1, post_url):
                    vid_dl += 1
                time.sleep(1)

        self.db.record_post_processed(
            post_id, bool(image_urls), bool(video_urls),
            len(image_urls), len(video_urls), post.get("type", "unknown"),
        )
        self._posts_processed += 1
        return img_dl, vid_dl

    def process_specific_post(self, post_id: str) -> Tuple[int, int]:
        """Download a single post by ID."""
        if not self.is_ready:
            return 0, 0
        try:
            response = self.tumblr_client.posts(self.blog_name, id=post_id)
            posts = response.get("posts", [])
            if posts:
                return self.process_post(posts[0], post_id, parallel_count=1)
        except Exception as e:
            logger.error(f"Error fetching post {post_id}: {e}")
        self._posts_processed += 1
        return 0, 0

    # ═══════════════════════════════════════════════════════════════
    # REBUILD DATABASE
    # ═══════════════════════════════════════════════════════════════

    def rebuild_database(self, progress_callback=None, stop_flag=None):
        """Rebuild database from files on disk."""
        logger.info("Rebuilding database from disk...")

        c = self.db.conn.cursor()
        for table in ["downloaded_images", "downloaded_videos", "post_text", "processed_posts", "failed_downloads"]:
            c.execute(f"DELETE FROM {table}")
        self.db.conn.commit()

        files_to_scan = []
        if self.images_dir.exists():
            files_to_scan.extend(
                (f, "image") for f in sorted(self.images_dir.iterdir())
                if f.is_file() and f.suffix.lower() in (".jpg", ".jpeg", ".png", ".gif", ".webp")
            )
        if self.videos_dir.exists():
            files_to_scan.extend(
                (f, "video") for f in sorted(self.videos_dir.iterdir())
                if f.is_file() and f.suffix.lower() in (".mp4", ".webm", ".mov")
            )

        image_count = video_count = errors = 0
        total = len(files_to_scan)

        for idx, (fp, media_type) in enumerate(files_to_scan):
            if stop_flag and stop_flag():
                break
            if progress_callback:
                progress_callback(idx + 1, total)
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
                    post_id=post_id, media_url=f"rebuilt://{fp.name}",
                    filename=fp.name, file_size=file_size, content_hash=content_hash,
                    media_type=media_type, width=width, height=height,
                )
                if media_type == "image":
                    image_count += 1
                else:
                    video_count += 1
            except Exception:
                errors += 1

        self.db.clear_processed_posts()
        logger.info(f"Rebuild complete. Images: {image_count}, Videos: {video_count}, Errors: {errors}")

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