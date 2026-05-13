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

        self.images_dir = self.output_dir / "images"
        self.videos_dir = self.output_dir / "videos"
        self.text_dir = self.output_dir / "text"
        self.images_dir.mkdir(exist_ok=True)
        self.videos_dir.mkdir(exist_ok=True)
        self.text_dir.mkdir(exist_ok=True)

        self.db = db or Database(self.output_dir / "downloads.db")
        self.db.init_tables()

        self.cfg = get_config()
        self.cfg.set_blog_config_dir(str(self.output_dir))

        self.tumblr_client = None
        self._init_tumblr_client()

        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "video/mp4,video/webm,image/webp,image/apng,image/*,*/*;q=0.8",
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
        self,
        limit: int = 1000,
        content_type: str = "all",
        batch_size: int = 20,
        progress_callback=None,
        stop_flag=None,
        stop_after_post_id: str = None,
    ) -> List[Dict]:
        if not self.is_ready:
            self._log("ERROR", "Tumblr client not ready. Check API keys in Settings.")
            return []

        self._progress_callback = progress_callback
        all_posts = []
        offset = 0
        consecutive_failures = 0
        first_batch_checked = False
        consecutive_fully_processed = 0
        total_available = 0
        batch_num = 0
        total_text_posts_found = 0

        self._log("INFO", f"{'='*60}")
        self._log("INFO", f"📥 FETCHING POSTS FROM: {self.blog_name}")
        self._log("INFO", f"{'='*60}")
        self._log("INFO", f"Settings: limit={limit}, content_type={content_type}, batch_size={batch_size}")
        self._log("INFO", f"Output: {self.output_dir}")

        db_status = self.db.get_status()
        self._log("INFO", f"Database: {db_status['total_images']} images, {db_status['total_videos']} videos from {db_status['total_processed']} posts")

        while len(all_posts) < limit:
            if stop_flag and stop_flag():
                self._log("INFO", "⏹ Fetch aborted by user")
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
                self._log("ERROR", f"API error (attempt {consecutive_failures}/3): {e}")
                if consecutive_failures >= 3:
                    self._log("ERROR", "Too many consecutive failures — stopping fetch")
                    break
                time.sleep(5)
                continue

            posts = response.get("posts", [])
            total_available = response.get("total_posts", 0)

            if not posts:
                self._log("INFO", "No more posts available from API")
                break

            if not first_batch_checked:
                first_batch_checked = True
                newest_post_id = str(posts[0].get("id", ""))
                newest_type = posts[0].get("type", "unknown")
                newest_date = posts[0].get("date", "unknown")

                self._log("INFO", f"🔍 Smart Scan: checking newest post...")
                self._log("INFO", f"   Newest post ID: {newest_post_id}")
                self._log("INFO", f"   Type: {newest_type}")
                self._log("INFO", f"   Date: {newest_date}")

                if self.db.is_post_processed(newest_post_id):
                    self._log("INFO", f"✅ Smart Scan: newest post ALREADY PROCESSED — nothing new!")
                    self._log("INFO", f"   Total posts available on blog: {total_available}")
                    break
                else:
                    self._log("INFO", f"🆕 Smart Scan: NEW CONTENT DETECTED!")
                    self._log("INFO", f"   Total posts available on blog: {total_available}")

            batch_photos = [p for p in posts if p.get("type") == "photo"]
            batch_videos = [p for p in posts if p.get("type") == "video"]
            batch_text = [p for p in posts if p.get("type") not in ("photo", "video")]

            self._log("INFO", f"")
            self._log("INFO", f"── Batch {batch_num} (offset={offset}, size={len(posts)}) ──")
            self._log("INFO", f"   📷 Photos: {len(batch_photos)}")
            self._log("INFO", f"   🎥 Videos: {len(batch_videos)}")
            self._log("INFO", f"   📝 Text/Other: {len(batch_text)}")

            if stop_after_post_id:
                new_unprocessed = []
                for p in posts:
                    pid = str(p.get("id", ""))
                    if pid == stop_after_post_id:
                        self._log("INFO", f"🛑 Smart Resume: reached last-seen post {stop_after_post_id}")
                        break
                    if not self.db.is_post_processed(pid):
                        new_unprocessed.append(p)
                all_posts.extend(new_unprocessed)
                self._log("INFO", f"   Added {len(new_unprocessed)} new posts. Stopping fetch.")
                if progress_callback:
                    progress_callback(len(all_posts), limit)
                break

            already_processed = [p for p in posts if self.db.is_post_processed(str(p.get("id", "")))]
            new_posts = [p for p in posts if not self.db.is_post_processed(str(p.get("id", "")))]

            if already_processed:
                self._log("INFO", f"   ⏭ Already processed in this batch: {len(already_processed)}")

            text_only = [p for p in new_posts if p.get("type") not in ("photo", "video")]
            if text_only:
                total_text_posts_found += len(text_only)
                self._log("INFO", f"   📝 Text-only posts found (will save text, skip media): {len(text_only)}")

            if content_type == "video":
                filtered_out = [p for p in new_posts if p.get("type") != "video"]
                new_posts = [p for p in new_posts if p.get("type") == "video"]
                if filtered_out:
                    self._log("INFO", f"   🔽 Filtered out (video-only mode): {len(filtered_out)}")
            elif content_type == "photo":
                filtered_out = [p for p in new_posts if p.get("type") != "photo"]
                new_posts = [p for p in new_posts if p.get("type") == "photo"]
                if filtered_out:
                    self._log("INFO", f"   🔽 Filtered out (photo-only mode): {len(filtered_out)}")

            if new_posts:
                all_posts.extend(new_posts)
                consecutive_fully_processed = 0
                self._log("INFO", f"   ✅ Added to queue: {len(new_posts)} posts")
                self._log("INFO", f"   📊 Total queued so far: {len(all_posts)}/{limit}")
            else:
                consecutive_fully_processed += 1
                self._log("INFO", f"   ℹ️ All {len(posts)} posts in this batch already processed")
                if consecutive_fully_processed >= 2:
                    self._log("INFO", "🛑 Two consecutive fully-processed batches — stopping fetch")
                    break

            if progress_callback:
                progress_callback(len(all_posts), limit)

            if offset + len(posts) >= total_available:
                self._log("INFO", "Reached end of available posts")
                break

            offset += len(posts)
            time.sleep(0.5)

        self._log("INFO", f"{'='*60}")
        self._log("INFO", f"📊 FETCH SUMMARY")
        self._log("INFO", f"{'='*60}")
        self._log("INFO", f"   Total new posts found: {len(all_posts)}")
        self._log("INFO", f"   Text-only posts (text saved, no media): {total_text_posts_found}")
        self._log("INFO", f"   Posts with media to download: {len(all_posts) - total_text_posts_found}")
        self._log("INFO", f"{'='*60}")

        return all_posts[:limit]

    # ═══════════════════════════════════════════════════════════════
    # TEXT SAVING
    # ═══════════════════════════════════════════════════════════════

    def save_post_text(self, post: Dict, post_id: str) -> bool:
        """Extract and save text content from a post. Skips if already saved."""
        c = self.db.conn.cursor()
        c.execute("SELECT 1 FROM post_text WHERE post_id = ?", (post_id,))
        if c.fetchone():
            return False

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

            preview = caption[:60] if caption else (title[:60] if title else body[:60] if body else "no text")
            self._log("INFO", f"   💾 Text saved: {text_file.name} — \"{preview}{'...' if len(str(preview)) >= 60 else ''}\"")
            return True
        except Exception as e:
            self._log("ERROR", f"   ❌ Error saving text: {e}")
            return False

    # ═══════════════════════════════════════════════════════════════
    # MEDIA EXTRACTION
    # ═══════════════════════════════════════════════════════════════

    def extract_media(self, post: Dict) -> Tuple[List[str], List[str]]:
        """Extract image and video URLs from a post. Handles all post types."""
        images, videos = [], []
        post_type = post.get("type", "unknown")

        # Method 1: Standard photo array (photo posts)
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

        # Method 2: Video posts
        if post_type == "video":
            video_url = post.get("video_url")
            if video_url:
                videos.append(video_url)
            player = post.get("player", [])
            if isinstance(player, list):
                for p in player:
                    if isinstance(p, dict) and p.get("embed_code"):
                        embed = p["embed_code"]
                        for m in re.findall(r'src=["\']([^"\']+\.mp4[^"\']*)["\']', embed, re.IGNORECASE):
                            if "tumblr.com" in m:
                                videos.append(m)

        # Method 3: Collect ALL HTML content from the post
        all_html = ""
        for field in ["body", "caption", "description", "text", "answer", "question"]:
            content = post.get(field, "")
            if content:
                all_html += content + " "

        # Method 4: Check trail/reblog data for embedded media
        trail = post.get("trail", [])
        if isinstance(trail, list):
            for t in trail:
                if isinstance(t, dict):
                    for field in ["body", "caption", "content"]:
                        content = t.get(field, "")
                        if content:
                            all_html += content + " "

        # Extract images from all collected HTML
        img_patterns = [
            r'<img[^>]+src=["\']([^"\']+)["\']',
            r'src=["\']([^"\']+\.(?:jpg|jpeg|png|gif|webp)[^"\']*)["\']',
            r'data-orig-src=["\']([^"\']+)["\']',
            r'data-src=["\']([^"\']+)["\']',
            r'<figure[^>]+data-orig-src=["\']([^"\']+)["\']',
            r'background-image:\s*url\(["\']?([^"\')\s]+)["\']?\)',
        ]
        for pat in img_patterns:
            for m in re.findall(pat, all_html, re.IGNORECASE):
                if "media.tumblr.com" in m or "static.tumblr.com" in m:
                    images.append(m)

        # Extract videos from all collected HTML
        vid_patterns = [
            r'<source[^>]+src=["\']([^"\']+\.mp4[^"\']*)["\']',
            r'<video[^>]+src=["\']([^"\']+\.mp4[^"\']*)["\']',
            r'src=["\']([^"\']+\.mp4[^"\']*)["\']',
            r'https://va\.media\.tumblr\.com/[^"\'<>\s]+\.mp4',
        ]
        for pat in vid_patterns:
            for m in re.findall(pat, all_html, re.IGNORECASE):
                if ".mp4" in m.lower() and "tumblr.com" in m:
                    videos.append(m)

        # Deduplicate while preserving order
        seen_i, seen_v = set(), set()
        unique_images, unique_videos = [], []
        for url in images:
            if url not in seen_i:
                seen_i.add(url)
                unique_images.append(url)
        for url in videos:
            if url not in seen_v:
                seen_v.add(url)
                unique_videos.append(url)

        return unique_images, unique_videos

    # ═══════════════════════════════════════════════════════════════
    # DOWNLOAD IMAGE
    # ═══════════════════════════════════════════════════════════════

    def download_image(self, img_url: str, post_id: str, img_number: int = 1, post_url: str = None) -> Optional[dict]:
        filename_short = Path(urlparse(img_url).path).name or img_url[-40:]

        if self.db.is_image_downloaded(img_url):
            self._log("INFO", f"      ⏭ Image #{img_number}: already downloaded — {filename_short}")
            self._images_skipped += 1
            return None

        self._log("INFO", f"      📥 Downloading image #{img_number}: {filename_short}")

        response = self._request_with_retry(img_url, timeout=30)
        if response is None or response.status_code != 200:
            self._log("ERROR", f"      ❌ Image #{img_number}: HTTP {getattr(response, 'status_code', 'N/A')}")
            self.db.record_failed_download(post_id, img_url, "HTTP error", "image")
            self._errors += 1
            return None

        content = response.content
        if len(content) < 100:
            self._log("WARNING", f"      ⚠ Image #{img_number}: too small ({len(content)} bytes), skipping")
            return None

        content_hash = self._hash_bytes(content)
        existing = self.db.is_duplicate_by_hash(content_hash, "image")
        if existing:
            self._log("INFO", f"      ⏭ Image #{img_number}: duplicate of {existing}")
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
            self._log("WARNING", f"      ⚠ Image #{img_number}: validation failed, removing {filename}")
            filepath.unlink()
            self._errors += 1
            return None

        self.db.record_download(
            post_id, img_url, filename, len(content), content_hash,
            "image", width, height, post_url=post_url,
        )
        size_kb = len(content) / 1024
        self._log("INFO", f"      ✅ Image #{img_number}: {filename} ({size_kb:.1f} KB, {width}x{height})")
        self._images_downloaded += 1
        return {"post_id": post_id, "url": img_url, "filename": filename, "size": len(content), "type": "image"}

    # ═══════════════════════════════════════════════════════════════
    # DOWNLOAD VIDEO
    # ═══════════════════════════════════════════════════════════════

    def download_video(self, vid_url: str, post_id: str, vid_number: int = 1, post_url: str = None) -> Optional[dict]:
        filename_short = Path(urlparse(vid_url).path).name or vid_url[-40:]

        if self.db.is_video_downloaded(vid_url):
            self._log("INFO", f"      ⏭ Video #{vid_number}: already downloaded — {filename_short}")
            self._videos_skipped += 1
            return None

        self._log("INFO", f"      📥 Downloading video #{vid_number}: {filename_short}")

        clean_url = vid_url.split("?")[0] if "?" in vid_url else vid_url
        response = self._request_with_retry(clean_url, timeout=120, stream=True)
        if response is None or response.status_code != 200:
            self._log("ERROR", f"      ❌ Video #{vid_number}: HTTP error")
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
            self._log("WARNING", f"      ⚠ Video #{vid_number}: too small ({file_size} bytes), removing")
            filepath.unlink()
            self._errors += 1
            return None

        content_hash = self._hash_file(filepath)
        if self.db.is_duplicate_by_hash(content_hash, "video"):
            self._log("INFO", f"      ⏭ Video #{vid_number}: duplicate hash, removing {filename}")
            filepath.unlink()
            self._videos_skipped += 1
            return None

        self.db.record_download(
            post_id, vid_url, filename, file_size, content_hash,
            "video", post_url=post_url,
        )
        size_mb = file_size / 1024 / 1024
        self._log("INFO", f"      ✅ Video #{vid_number}: {filename} ({size_mb:.1f} MB)")
        self._videos_downloaded += 1
        return {"post_id": post_id, "url": vid_url, "filename": filename, "size": file_size, "type": "video"}

    # ═══════════════════════════════════════════════════════════════
    # PARALLEL DOWNLOADS
    # ═══════════════════════════════════════════════════════════════

    def download_media_parallel(
        self, image_urls, video_urls, post_id, parallel_count=4, stop_flag=None, post_url=None
    ) -> Tuple[int, int]:
        tasks = [(url, "image", i + 1) for i, url in enumerate(image_urls)]
        tasks += [(url, "video", j + 1) for j, url in enumerate(video_urls)]

        if not tasks:
            return 0, 0

        parallel_count = max(1, min(parallel_count, len(tasks), 8))
        self._log("INFO", f"      ⏳ Parallel download: {len(tasks)} files with {parallel_count} workers...")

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
                except Exception as e:
                    self._log("ERROR", f"      ❌ Parallel task failed: {e}")
                    self._errors += 1

        return img_dl, vid_dl

    # ═══════════════════════════════════════════════════════════════
    # POST PROCESSING
    # ═══════════════════════════════════════════════════════════════

    def process_post(self, post: Dict, post_id: str, parallel_count: int = 1, stop_flag=None) -> Tuple[int, int]:
        post_type = post.get("type", "unknown")
        post_url = post.get("post_url", f"https://{self.blog_name}.tumblr.com/post/{post_id}")
        note_count = post.get("note_count", 0)
        tags_list = post.get("tags", [])

        self._log("INFO", f"")
        self._log("INFO", f"   {'─'*50}")
        self._log("INFO", f"   📌 Post {post_id}")
        self._log("INFO", f"      Type: {post_type}")
        self._log("INFO", f"      URL: {post_url}")
        if note_count:
            self._log("INFO", f"      Notes: {note_count}")
        if tags_list:
            self._log("INFO", f"      Tags: {', '.join(tags_list[:10])}")

        text_saved = self.save_post_text(post, post_id)
        if text_saved:
            self._text_saved += 1

        image_urls, video_urls = self.extract_media(post)

        if not image_urls and not video_urls:
            if post_type not in ("photo", "video"):
                self._log("INFO", f"      ℹ️ Text-only post — no media to download")
            else:
                self._log("WARNING", f"      ⚠ No media URLs found for {post_type} post")
            self.db.record_post_processed(post_id, post_type=post_type)
            self._posts_processed += 1
            return 0, 0

        self._log("INFO", f"      📷 Images found: {len(image_urls)}")
        self._log("INFO", f"      🎥 Videos found: {len(video_urls)}")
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

        self._log("INFO", f"      📊 Post summary: {img_dl} images, {vid_dl} videos downloaded")

        self.db.record_post_processed(
            post_id, bool(image_urls), bool(video_urls),
            len(image_urls), len(video_urls), post_type,
        )
        self._posts_processed += 1
        return img_dl, vid_dl

    def process_specific_post(self, post_id: str) -> Tuple[int, int]:
        if not self.is_ready:
            return 0, 0
        self._log("INFO", f"Fetching specific post: {post_id}")
        try:
            response = self.tumblr_client.posts(self.blog_name, id=post_id)
            posts = response.get("posts", [])
            if posts:
                return self.process_post(posts[0], post_id, parallel_count=1)
            else:
                self._log("WARNING", f"No post found with ID {post_id}")
        except Exception as e:
            self._log("ERROR", f"Error fetching post {post_id}: {e}")
        self._posts_processed += 1
        return 0, 0

    # ═══════════════════════════════════════════════════════════════
    # REBUILD DATABASE
    # ═══════════════════════════════════════════════════════════════

    def rebuild_database(self, progress_callback=None, stop_flag=None):
        self._log("INFO", f"{'='*60}")
        self._log("INFO", "🔨 REBUILDING DATABASE FROM DISK")
        self._log("INFO", f"{'='*60}")

        c = self.db.conn.cursor()
        for table in ["downloaded_images", "downloaded_videos", "post_text", "processed_posts", "failed_downloads"]:
            c.execute(f"DELETE FROM {table}")
        self.db.conn.commit()
        self._log("INFO", "Cleared existing database records")

        files_to_scan = []
        if self.images_dir.exists():
            img_files = [f for f in sorted(self.images_dir.iterdir())
                        if f.is_file() and f.suffix.lower() in (".jpg", ".jpeg", ".png", ".gif", ".webp")]
            files_to_scan.extend((f, "image") for f in img_files)
            self._log("INFO", f"Found {len(img_files)} image files on disk")
        if self.videos_dir.exists():
            vid_files = [f for f in sorted(self.videos_dir.iterdir())
                        if f.is_file() and f.suffix.lower() in (".mp4", ".webm", ".mov")]
            files_to_scan.extend((f, "video") for f in vid_files)
            self._log("INFO", f"Found {len(vid_files)} video files on disk")

        image_count = video_count = errors = 0
        total = len(files_to_scan)

        for idx, (fp, media_type) in enumerate(files_to_scan):
            if stop_flag and stop_flag():
                self._log("INFO", "Rebuild aborted by user")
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
            except Exception as e:
                self._log("WARNING", f"Skipped {fp.name}: {e}")
                errors += 1

        self.db.clear_processed_posts()
        self._log("INFO", f"{'='*60}")
        self._log("INFO", f"📊 REBUILD COMPLETE")
        self._log("INFO", f"   Images registered: {image_count}")
        self._log("INFO", f"   Videos registered: {video_count}")
        self._log("INFO", f"   Errors/skipped: {errors}")
        self._log("INFO", f"{'='*60}")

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