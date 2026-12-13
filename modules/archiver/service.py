"""
Archiver service — download engine for Tumblr blogs.

Split into three classes so each piece is testable independently:

    PostFetcher       — talks to the Tumblr API, handles pagination,
                        smart scan, stop flags, content-type filters.
    MediaDownloader   — downloads a single image/video URL, validates,
                        dedups, records to the DB.
    ArchiverService   — facade that composes the two and exposes
                        process_post(), rebuild_database(), get_stats().

Auth modes:
    - Consumer key only  → plain `requests` against the public v2 API.
                          Works for any public blog.
    - Full OAuth (4 keys) → `pytumblr` client. Required for private
                            blogs and the notes endpoint.

The extraction functions (extract_media, save_post_text, etc.) are pure
and don't touch the network, so tests can hit them with mocked post
dicts.
"""

import hashlib
import json as json_module
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

import requests

from core.config import BlogConfig, get_config
from modules.archiver.database import ArchiverDatabase

logger = logging.getLogger(__name__)

API_BASE = "https://api.tumblr.com/v2"
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".gif", ".webp")
VIDEO_EXTS = (".mp4", ".webm", ".mov")

StopFlag = Optional[Callable[[], bool]]


# ═══════════════════════════════════════════════════════════════════
# Pure helpers — no network, no DB, easily testable
# ═══════════════════════════════════════════════════════════════════


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hash_file(filepath: Path) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_image(filepath: Path) -> tuple[bool, Optional[int], Optional[int]]:
    """Returns (is_valid, width, height)."""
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


def _is_direct_tumblr_video_url(url: str, media_type: str = "") -> bool:
    """Accept direct Tumblr video assets, not a post/embed page URL."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    is_tumblr_host = host == "tumblr.com" or host.endswith(".tumblr.com")
    is_video_asset = Path(parsed.path).suffix.lower() in VIDEO_EXTS
    is_video_asset = is_video_asset or media_type.lower().startswith("video/")
    return parsed.scheme in ("http", "https") and is_tumblr_host and is_video_asset


def extract_media(post: dict) -> tuple[list[str], list[str]]:
    """
    Extract image and video URLs from a Tumblr post.
    NPF-first, with legacy fallback. Pure — no network access.

    For each image block, picks the LARGEST media variant (not the
    first in the list) — Tumblr returns multiple sizes and the largest
    is what we actually want to archive.
    """
    images: list[str] = []
    videos: list[str] = []

    # ── 1. NPF content blocks ────────────────────────────────────
    for block in post.get("content", []):
        btype = block.get("type")

        if btype == "image":
            media = block.get("media", [])
            if isinstance(media, dict):
                media = [media]
            # Pick the largest variant by area
            best = max(
                (
                    m for m in media
                    if isinstance(m, dict) and m.get("url") and "tumblr.com" in m["url"]
                ),
                key=lambda m: (m.get("width") or 0) * (m.get("height") or 0),
                default=None,
            )
            if best and best["url"] not in images:
                images.append(best["url"])

        elif btype == "video":
            # NPF says `url` is the fallback when `media` is absent. Treating
            # both fields as separate assets can save two encodings of one
            # video (often different sizes), one of which may not play.
            media = block.get("media")
            media_items = [media] if isinstance(media, dict) else media if isinstance(media, list) else []
            direct_media = [
                item for item in media_items
                if isinstance(item, dict)
                and item.get("url")
                and _is_direct_tumblr_video_url(item["url"], item.get("type", ""))
            ]
            selected_url = None
            if direct_media:
                selected = max(
                    direct_media,
                    key=lambda item: (item.get("width") or 0) * (item.get("height") or 0),
                )
                selected_url = selected["url"]
            elif block.get("url") and _is_direct_tumblr_video_url(block["url"]):
                selected_url = block["url"]

            if selected_url and selected_url not in videos:
                videos.append(selected_url)

            poster = block.get("poster") or []
            posters = [poster] if isinstance(poster, dict) else poster if isinstance(poster, list) else []
            for item in posters:
                if isinstance(item, dict) and item.get("url") and "tumblr.com" in item["url"]:
                    if item["url"] not in images:
                        images.append(item["url"])

            # Parse a direct Tumblr MP4 from embed markup only when the block
            # did not expose a usable media URL.
            if not selected_url:
                embed = block.get("embed_html", "")
                for m in re.findall(r'src=["\']([^"\']+\.mp4[^"\']*)["\']', embed, re.IGNORECASE):
                    if _is_direct_tumblr_video_url(m) and m not in videos:
                        videos.append(m)
                        break

    # ── 2. Legacy fallback ───────────────────────────────────────
    if not images and not videos:
        for photo in post.get("photos", []) if isinstance(post.get("photos"), list) else []:
            if isinstance(photo, dict):
                orig = photo.get("original_size", {})
                if isinstance(orig, dict) and orig.get("url"):
                    images.append(orig["url"])

        if post.get("type") == "video":
            if post.get("video_url") and _is_direct_tumblr_video_url(post["video_url"]):
                videos.append(post["video_url"])
            if not videos:
                for p in post.get("player", []) or []:
                    if isinstance(p, dict) and p.get("embed_code"):
                        for m in re.findall(r'src=["\']([^"\']+\.mp4[^"\']*)["\']', p["embed_code"], re.IGNORECASE):
                            if _is_direct_tumblr_video_url(m):
                                videos.append(m)
                                break
                    if videos:
                        break

        all_html = ""
        for field in ("body", "caption", "description", "text", "answer", "question"):
            v = post.get(field, "")
            if isinstance(v, list):
                v = " ".join(str(x) for x in v)
            elif not isinstance(v, str):
                v = str(v)
            if v:
                all_html += v + " "

        for t in post.get("trail", []) or []:
            if isinstance(t, dict):
                for field in ("body", "caption", "content"):
                    v = t.get(field, "")
                    if isinstance(v, list):
                        v = " ".join(str(x) for x in v)
                    elif not isinstance(v, str):
                        v = str(v)
                    if v:
                        all_html += v + " "

        for pat in (
            r'<img[^>]+src=["\']([^"\']+)["\']',
            r'src=["\']([^"\']+\.(?:jpg|jpeg|png|gif|webp)[^"\']*)["\']',
            r'data-orig-src=["\']([^"\']+)["\']',
            r'data-src=["\']([^"\']+)["\']',
        ):
            for m in re.findall(pat, all_html, re.IGNORECASE):
                if ("media.tumblr.com" in m or "static.tumblr.com" in m) and m not in images:
                    images.append(m)

        for pat in (
            r'<source[^>]+src=["\']([^"\']+\.mp4[^"\']*)["\']',
            r'<video[^>]+src=["\']([^"\']+\.mp4[^"\']*)["\']',
            r'https://va\.media\.tumblr\.com/[^"\'<>\s]+\.mp4',
        ):
            for m in re.findall(pat, all_html, re.IGNORECASE):
                if "tumblr.com" in m and m not in videos:
                    videos.append(m)

        for npf_match in re.findall(r"data-npf='({[^']+})'", all_html):
            try:
                npf = json_module.loads(npf_match)
                for u in (npf.get("url", ""), (npf.get("media") or {}).get("url", "")):
                    if u and "tumblr.com" in u and u not in videos:
                        videos.append(u)
            except Exception:
                pass

    return list(dict.fromkeys(images)), list(dict.fromkeys(videos))


def extract_post_text(post: dict) -> dict:
    """Pull title/body/caption/tags/url/date out of a post. Pure."""
    title = ""
    body = ""
    caption = post.get("caption", "") or ""
    tags = ", ".join(post["tags"]) if isinstance(post.get("tags"), list) else ""

    for block in post.get("content", []) or []:
        if block.get("type") == "text":
            t = block.get("text", "")
            if t:
                body = f"{body}\n\n{t}" if body else t

    if not body:
        body = post.get("body", "") or ""

    return {
        "title": title,
        "body": body,
        "caption": caption,
        "tags": tags,
        "post_url": post.get("post_url", ""),
        "post_date": post.get("date", ""),
        "post_type": post.get("type", "unknown"),
    }


def _clean_html(text: str) -> str:
    """Strip tags and collapse blank lines — used when writing .txt files."""
    return re.sub(r"\n\s*\n", "\n\n", re.sub(r"<[^>]+>", "", text))


# ═══════════════════════════════════════════════════════════════════
# PostFetcher — talks to the Tumblr API
# ═══════════════════════════════════════════════════════════════════


class PostFetcher:
    """
    Fetches a blog's post list, applying smart-scan and content-type
    filters. Does not download media or write anything to disk.

    Auth:
      - If full OAuth is configured, uses pytumblr (works on private
        blogs and returns richer data).
      - Otherwise, falls back to plain requests against the public API
        with just the consumer key — works for public blogs.
    """

    def __init__(self, blog_name: str, db: ArchiverDatabase, log: Callable[[str, str], None]):
        self.blog_name = blog_name
        self.db = db
        self._log = log
        cfg = get_config()
        self._consumer_key = cfg.get("tumblr_consumer_key", "")
        self._has_oauth = cfg.has_tumblr_keys
        self._tumblr_client = None
        if self._has_oauth:
            import pytumblr
            self._tumblr_client = pytumblr.TumblrRestClient(
                cfg.get("tumblr_consumer_key"),
                cfg.get("tumblr_consumer_secret"),
                cfg.get("tumblr_oauth_token"),
                cfg.get("tumblr_oauth_secret"),
            )

    @property
    def is_ready(self) -> bool:
        return bool(self._consumer_key)

    @property
    def has_oauth(self) -> bool:
        return self._has_oauth

    def fetch(
        self,
        limit: int = 1000,
        content_type: str = "all",
        batch_size: int = 20,
        progress_callback: Optional[Callable[[int, int], None]] = None,
        stop_flag: StopFlag = None,
        tags: Optional[str] = None,
    ) -> list[dict]:
        if not self.is_ready:
            self._log("ERROR", "Tumblr consumer key not configured.")
            return []

        all_posts: list[dict] = []
        offset = 0
        consecutive_failures = 0
        consecutive_processed_batches = 0
        first_batch_checked = False
        total_available = 0

        tag_param = None
        if tags:
            parts = [t.strip() for t in tags.split(",") if t.strip()]
            if parts:
                tag_param = parts[0]

        self._log("INFO", f"📥 FETCHING: {self.blog_name} (limit={limit}, type={content_type})")

        while len(all_posts) < limit:
            if stop_flag and stop_flag():
                self._log("INFO", "⏹ Fetch aborted by user")
                break

            try:
                batch = self._fetch_batch(offset, min(batch_size, 20), content_type, tag_param)
                posts = batch.get("posts", [])
                total_available = batch.get("total_posts", 0)
                consecutive_failures = 0
            except Exception as exc:
                consecutive_failures += 1
                self._log("ERROR", f"API error: {exc}")
                if consecutive_failures >= 3:
                    break
                time.sleep(5)
                continue

            if not posts:
                break

            if not first_batch_checked:
                first_batch_checked = True
                newest_id = str(posts[0].get("id", ""))
                if content_type == "all" and not tag_param and self.db.is_post_processed(newest_id):
                    self._log("INFO", "✅ Smart Scan: nothing new!")
                    break
                self._log("INFO", f"🆕 New content! Total available: {total_available}")

            unprocessed_posts = [
                p for p in posts
                if not self.db.is_post_processed(str(p.get("id", "")))
            ]
            new_posts = unprocessed_posts

            if content_type == "photo":
                new_posts = [
                    p for p in new_posts
                    if p.get("type") == "photo"
                    or bool(p.get("photos"))
                    or any(
                        isinstance(block, dict) and block.get("type") == "image"
                        for block in p.get("content", [])
                    )
                ]
            elif content_type == "video":
                new_posts = [p for p in new_posts if extract_media(p)[1]]

            if new_posts:
                all_posts.extend(new_posts)
                consecutive_processed_batches = 0
                self._log("INFO", f"   ✅ +{len(new_posts)} posts (total: {len(all_posts)})")
            elif not unprocessed_posts:
                consecutive_processed_batches += 1
                if consecutive_processed_batches >= 2 and not tag_param:
                    self._log("INFO", "🛑 Two fully-processed batches — stopping")
                    break
            else:
                # Unprocessed posts that don't match this media filter aren't
                # evidence that the batches have already been archived.
                consecutive_processed_batches = 0

            if progress_callback:
                progress_callback(len(all_posts), limit)

            if offset + len(posts) >= total_available:
                break
            offset += len(posts)
            time.sleep(0.5)

        return all_posts[:limit]

    def _fetch_batch(self, offset: int, limit: int, content_type: str, tag: Optional[str]) -> dict:
        kwargs = {"offset": offset, "limit": limit, "npf": True, "filter": "raw"}
        if tag:
            kwargs["tag"] = tag

        if self._tumblr_client is not None:
            if content_type == "photo":
                return self._tumblr_client.posts(self.blog_name, type="photo", **kwargs)
            if content_type == "video":
                return self._tumblr_client.posts(self.blog_name, type="video", **kwargs)
            return self._tumblr_client.posts(self.blog_name, **kwargs)

        # API-key-only fallback
        params = {"api_key": self._consumer_key, **kwargs}
        if content_type == "photo":
            params["type"] = "photo"
        elif content_type == "video":
            params["type"] = "video"

        url = f"{API_BASE}/blog/{self.blog_name}.tumblr.com/posts"
        resp = requests.get(url, params=params, timeout=30)
        resp.raise_for_status()
        return resp.json().get("response", {})


# ═══════════════════════════════════════════════════════════════════
# MediaDownloader — one URL at a time
# ═══════════════════════════════════════════════════════════════════


class MediaDownloader:
    """
    Downloads individual images/videos, validates, dedups by hash, and
    records to the DB. One instance per ArchiverService — keeps one
    requests.Session per calling thread for safe parallel downloads.
    """

    def __init__(
        self,
        images_dir: Path,
        videos_dir: Path,
        db: ArchiverDatabase,
        log: Callable[[str, str], None],
        referer: str = "",
    ):
        self.images_dir = images_dir
        self.videos_dir = videos_dir
        self.db = db
        self._log = log
        self._headers = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
            "Accept": "image/*,video/*,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        if referer:
            self._headers["Referer"] = referer
        self._session_local = threading.local()
        self._sessions: list[requests.Session] = []
        self._sessions_lock = threading.Lock()
        self._dedupe_lock = threading.Lock()

    def _get_session(self) -> requests.Session:
        session = getattr(self._session_local, "session", None)
        if session is None:
            session = requests.Session()
            session.headers.update(self._headers)
            self._session_local.session = session
            with self._sessions_lock:
                self._sessions.append(session)
        return session

    def close(self) -> None:
        with self._sessions_lock:
            sessions, self._sessions = self._sessions, []
        for session in sessions:
            session.close()

    def download_image(
        self, url: str, post_id: str, number: int = 1, post_url: Optional[str] = None
    ) -> Optional[dict]:
        original = Path(urlparse(url).path).name or url[-40:]

        if self.db.is_image_downloaded(url):
            self._log("INFO", f"      ⏭ Image #{number}: already downloaded — {original}")
            return None

        self._log("INFO", f"      📥 Image #{number}: {original}")
        resp = self._request(url, timeout=30)
        if resp is None or resp.status_code != 200:
            self._log("ERROR", f"      ❌ Image #{number}: HTTP error — {original}")
            self.db.record_failed_download(post_id, url, "HTTP error", "image")
            return None

        content = resp.content
        if len(content) < 100:
            self._log("WARNING", f"      ⚠ Image #{number}: too small")
            self.db.record_failed_download(post_id, url, "Response was too small", "image")
            return None

        content_hash = hash_bytes(content)
        ext = Path(urlparse(url).path).suffix.lower()
        if ext not in IMAGE_EXTS:
            ct = resp.headers.get("content-type", "")
            ext = ".jpg" if "jpeg" in ct else ".png" if "png" in ct else ".gif" if "gif" in ct else ".webp" if "webp" in ct else ".jpg"

        filename = f"{post_id}_{number}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}{ext}"
        filepath = self.images_dir / filename
        filepath.write_bytes(content)

        ok, width, height = validate_image(filepath)
        if not ok:
            filepath.unlink(missing_ok=True)
            self._log("WARNING", f"      ⚠ Image #{number}: validation failed")
            self.db.record_failed_download(post_id, url, "Image validation failed", "image")
            return None

        with self._dedupe_lock:
            existing = self.db.is_duplicate_by_hash(content_hash, "image")
            if existing:
                filepath.unlink(missing_ok=True)
                self.db.record_download(
                    post_id, url, existing, len(content), content_hash, "image",
                    post_url=post_url, duplicate_of=existing, original_filename=original,
                )
                self._log("INFO", f"      ⏭ Image #{number}: duplicate of {existing}")
                return None
            self.db.record_download(
                post_id, url, filename, len(content), content_hash,
                "image", width, height, post_url=post_url, original_filename=original,
            )
        self._log("INFO", f"      ✅ Image #{number}: {filename} ({len(content)/1024:.1f} KB, {width}x{height})")
        return {"type": "image", "filename": filename, "size": len(content)}

    def download_video(
        self, url: str, post_id: str, number: int = 1, post_url: Optional[str] = None
    ) -> Optional[dict]:
        original = Path(urlparse(url).path).name or url[-40:]

        if self.db.is_video_downloaded(url):
            self._log("INFO", f"      ⏭ Video #{number}: already downloaded — {original}")
            return None

        self._log("INFO", f"      📥 Video #{number}: {original}")
        clean_url = url.split("?")[0] if "?" in url else url
        resp = self._request(clean_url, timeout=120, stream=True)
        if resp is None or resp.status_code != 200:
            self._log("ERROR", f"      ❌ Video #{number}: HTTP error")
            self.db.record_failed_download(post_id, url, "HTTP error", "video")
            return None

        ext = Path(urlparse(clean_url).path).suffix.lower()
        if ext not in VIDEO_EXTS:
            ext = ".mp4"

        filename = f"{post_id}_video_{number}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}{ext}"
        filepath = self.videos_dir / filename

        size = 0
        try:
            with open(filepath, "wb") as f:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        f.write(chunk)
                        size += len(chunk)
        except requests.RequestException as exc:
            filepath.unlink(missing_ok=True)
            self._log("ERROR", f"      ❌ Video #{number}: download interrupted — {exc}")
            self.db.record_failed_download(post_id, url, str(exc), "video")
            return None

        if size < 1000:
            filepath.unlink(missing_ok=True)
            self._log("WARNING", f"      ⚠ Video #{number}: too small ({size} bytes)")
            self.db.record_failed_download(post_id, url, "Response was too small", "video")
            return None

        content_hash = hash_file(filepath)
        with self._dedupe_lock:
            existing = self.db.is_duplicate_by_hash(content_hash, "video")
            if existing:
                filepath.unlink(missing_ok=True)
                self.db.record_download(
                    post_id, url, existing, size, content_hash, "video",
                    post_url=post_url, duplicate_of=existing, original_filename=original,
                )
                self._log("INFO", f"      ⏭ Video #{number}: duplicate of {existing}")
                return None
            self.db.record_download(
                post_id, url, filename, size, content_hash,
                "video", post_url=post_url, original_filename=original,
            )
        self._log("INFO", f"      ✅ Video #{number}: {filename} ({size/1024/1024:.1f} MB)")
        return {"type": "video", "filename": filename, "size": size}

    def _request(self, url: str, max_attempts: int = 4, stream: bool = False, **kwargs):
        for attempt in range(max_attempts):
            try:
                resp = self._get_session().get(url, stream=stream, **kwargs)
                if resp.status_code == 200:
                    return resp
                if resp.status_code == 429 or resp.status_code >= 500:
                    time.sleep(2 ** attempt)
                    continue
                return resp
            except requests.RequestException:
                time.sleep(2 ** attempt)
        return None


# ═══════════════════════════════════════════════════════════════════
# ArchiverService — the facade
# ═══════════════════════════════════════════════════════════════════


class ArchiverService:
    """
    Facade over PostFetcher + MediaDownloader. One instance per blog.
    Constructed and used inside a single worker thread; not shared.
    """

    def __init__(self, blog_name: str, output_dir: str) -> None:
        self.blog_name = blog_name
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self.images_dir = self.output_dir / "images"
        self.videos_dir = self.output_dir / "videos"
        self.text_dir = self.output_dir / "text"
        for d in (self.images_dir, self.videos_dir, self.text_dir):
            d.mkdir(exist_ok=True)

        self.db = ArchiverDatabase(self.output_dir / "downloads.db")
        self.blog_config = BlogConfig(blog_name, str(self.output_dir))

        self._log_callback: Optional[Callable[[str, str], None]] = None
        self._fetcher = PostFetcher(blog_name, self.db, self._log)
        self._downloader: Optional[MediaDownloader] = None

        self.reset_counters()

    # ── Logging ──────────────────────────────────────────────────

    def set_log_callback(self, callback: Callable[[str, str], None]) -> None:
        self._log_callback = callback

    def _log(self, level: str, message: str) -> None:
        getattr(logger, level.lower(), logger.info)(message)
        if self._log_callback:
            self._log_callback(level, message)

    # ── Readiness ────────────────────────────────────────────────

    @property
    def is_ready(self) -> bool:
        return self._fetcher.is_ready

    @property
    def has_oauth(self) -> bool:
        return self._fetcher.has_oauth

    # ── Stats ────────────────────────────────────────────────────

    def reset_counters(self) -> None:
        self._posts_processed = 0
        self._text_saved = 0
        self._images_found = 0
        self._images_downloaded = 0
        self._images_skipped = 0
        self._videos_found = 0
        self._videos_downloaded = 0
        self._videos_skipped = 0
        self._errors = 0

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

    # ── Fetch ────────────────────────────────────────────────────

    def fetch_posts(self, **kwargs) -> list[dict]:
        return self._fetcher.fetch(**kwargs)

    # ── Post processing ──────────────────────────────────────────

    def process_post(
        self,
        post: dict,
        post_id: str,
        parallel_count: int = 1,
        stop_flag: StopFlag = None,
    ) -> tuple[int, int]:
        post_type = post.get("type", "unknown")
        post_url = post.get("post_url", "")
        post_date = post.get("date", "")

        self._log("INFO", f"   📌 Post {post_id} ({post_type})")
        if post.get("note_count"):
            self._log("INFO", f"      Notes: {post.get('note_count')}")

        if self._save_text(post, post_id):
            self._text_saved += 1

        image_urls, video_urls = extract_media(post)
        self._log("INFO", f"      📷 {len(image_urls)} images, 🎥 {len(video_urls)} videos")

        if not image_urls and not video_urls:
            self.db.record_post_processed(post_id, post_type=post_type, post_date=post_date)
            self._posts_processed += 1
            return 0, 0

        self._images_found += len(image_urls)
        self._videos_found += len(video_urls)

        downloader = self._get_downloader()
        img_dl = vid_dl = 0

        if parallel_count > 1 and (len(image_urls) + len(video_urls)) > 1:
            img_dl, vid_dl = self._download_parallel(
                downloader, image_urls, video_urls, post_id, parallel_count, stop_flag, post_url
            )
        else:
            for j, url in enumerate(image_urls):
                if stop_flag and stop_flag():
                    break
                if downloader.download_image(url, post_id, j + 1, post_url):
                    img_dl += 1
                time.sleep(0.5)
            for j, url in enumerate(video_urls):
                if stop_flag and stop_flag():
                    break
                if downloader.download_video(url, post_id, j + 1, post_url):
                    vid_dl += 1
                time.sleep(1)

        self._images_downloaded += img_dl
        self._videos_downloaded += vid_dl
        self._images_skipped += max(0, len(image_urls) - img_dl)
        self._videos_skipped += max(0, len(video_urls) - vid_dl)

        # A partially downloaded post must be eligible for the next scan.
        if stop_flag and stop_flag():
            self._log("INFO", f"      ⏸ Post {post_id} left incomplete so it can resume next run")
            return img_dl, vid_dl

        all_media_resolved = all(
            self.db.is_image_downloaded(url) for url in image_urls
        ) and all(self.db.is_video_downloaded(url) for url in video_urls)
        if not all_media_resolved:
            self._log("WARNING", f"      ⚠ Post {post_id} has media that did not download; it will be retried")
            return img_dl, vid_dl

        self.db.record_post_processed(
            post_id,
            bool(image_urls),
            bool(video_urls),
            len(image_urls),
            len(video_urls),
            post_type,
            post_date=post_date,
        )
        self._posts_processed += 1
        return img_dl, vid_dl

    def process_specific_post(self, post_id: str) -> tuple[int, int]:
        if not self.is_ready:
            return 0, 0
        try:
            batch = self._fetcher._fetch_batch(0, 1, "all", None)
            posts = [p for p in batch.get("posts", []) if str(p.get("id")) == post_id]
            if posts:
                return self.process_post(posts[0], post_id, parallel_count=1)
        except Exception as exc:
            self._log("ERROR", f"Error fetching post {post_id}: {exc}")
        return 0, 0

    def _save_text(self, post: dict, post_id: str) -> bool:
        c = self.db.conn.cursor()
        c.execute("SELECT 1 FROM post_text WHERE post_id = ?", (post_id,))
        if c.fetchone():
            return False

        info = extract_post_text(post)
        if not any((info["title"], info["body"], info["caption"], info["tags"])):
            return False

        post_url = info["post_url"] or f"https://{self.blog_name}.tumblr.com/post/{post_id}"
        self.db.save_post_text(
            post_id, info["title"], info["body"], info["caption"],
            info["tags"], post_url, info["post_date"],
        )

        text_file = self.text_dir / f"{post_id}.txt"
        try:
            with open(text_file, "w", encoding="utf-8") as f:
                f.write(f"Post ID: {post_id}\n")
                f.write(f"URL: {post_url}\n")
                f.write(f"Type: {info['post_type']}\n")
                if info["post_date"]:
                    f.write(f"Posted: {info['post_date']}\n")
                f.write("=" * 70 + "\n\n")
                if info["title"]:
                    f.write(f"TITLE:\n{info['title']}\n\n")
                if info["body"]:
                    f.write(f"BODY:\n{_clean_html(info['body'])}\n\n")
                if info["caption"]:
                    f.write(f"CAPTION:\n{_clean_html(info['caption'])}\n\n")
                if info["tags"]:
                    f.write(f"TAGS:\n{info['tags']}\n")
            self._log("INFO", f"   💾 Text saved: {text_file.name}")
            return True
        except OSError as exc:
            self._log("ERROR", f"   ❌ Error saving text: {exc}")
            return False

    def _get_downloader(self) -> MediaDownloader:
        if self._downloader is None:
            self._downloader = MediaDownloader(
                self.images_dir, self.videos_dir, self.db, self._log,
                referer=f"https://{self.blog_name}.tumblr.com/",
            )
        return self._downloader

    def _download_parallel(
        self,
        downloader: MediaDownloader,
        image_urls: list[str],
        video_urls: list[str],
        post_id: str,
        parallel_count: int,
        stop_flag: StopFlag,
        post_url: Optional[str],
    ) -> tuple[int, int]:
        tasks = [(u, "image", i + 1) for i, u in enumerate(image_urls)]
        tasks += [(u, "video", i + 1) for i, u in enumerate(video_urls)]
        parallel_count = max(1, min(parallel_count, len(tasks), 8))
        img_dl = vid_dl = 0

        with ThreadPoolExecutor(max_workers=parallel_count) as executor:
            futures = {}
            for url, kind, num in tasks:
                if stop_flag and stop_flag():
                    break
                fn = downloader.download_image if kind == "image" else downloader.download_video
                futures[executor.submit(fn, url, post_id, num, post_url)] = kind

            for future in as_completed(futures):
                if stop_flag and stop_flag():
                    for f in futures:
                        f.cancel()
                    break
                try:
                    result = future.result(timeout=300)
                    if result:
                        if futures[future] == "image":
                            img_dl += 1
                        else:
                            vid_dl += 1
                except Exception:
                    self._errors += 1

        return img_dl, vid_dl

    # ── Rebuild ──────────────────────────────────────────────────

    def rebuild_database(
        self,
        progress_callback: Optional[Callable[[int, int], None]] = None,
        stop_flag: StopFlag = None,
    ) -> None:
        self._log("INFO", "🔨 Rebuilding database from files on disk...")

        files: list[tuple[Path, str]] = []
        if self.images_dir.exists():
            files.extend(
                (f, "image") for f in sorted(self.images_dir.iterdir())
                if f.is_file() and f.suffix.lower() in IMAGE_EXTS
            )
        if self.videos_dir.exists():
            files.extend(
                (f, "video") for f in sorted(self.videos_dir.iterdir())
                if f.is_file() and f.suffix.lower() in VIDEO_EXTS
            )

        total = len(files)
        staged: list[tuple[Path, str, str, int, str, int | None, int | None]] = []
        for idx, (fp, kind) in enumerate(files):
            if stop_flag and stop_flag():
                self._log("INFO", "⏸ Rebuild cancelled; the current database was kept unchanged.")
                return
            if progress_callback:
                progress_callback(idx + 1, total)
            try:
                post_id = fp.stem.split("_")[0]
                size = fp.stat().st_size
                content_hash = hash_file(fp)
                width = height = None
                if kind == "image":
                    ok, width, height = validate_image(fp)
                    if not ok:
                        self._log("WARNING", f"Skipping invalid image {fp.name}")
                        continue
                staged.append((fp, kind, post_id, size, content_hash, width, height))
            except Exception:
                self._errors += 1

        if stop_flag and stop_flag():
            self._log("INFO", "⏸ Rebuild cancelled; the current database was kept unchanged.")
            return

        # Apply the staged result in one transaction, only after the full scan.
        # Keep post_text and failed_downloads: file-based reconstruction cannot
        # reliably recreate either of those datasets.
        with self.db._lock:
            conn = self.db.conn
            try:
                conn.execute("BEGIN")
                conn.execute("DELETE FROM downloaded_images")
                conn.execute("DELETE FROM downloaded_videos")
                conn.execute("DELETE FROM processed_posts")
                post_counts: dict[str, list[int]] = {}
                for fp, kind, post_id, size, content_hash, width, height in staged:
                    if kind == "image":
                        conn.execute(
                            """INSERT INTO downloaded_images
                            (post_id, image_url, content_hash, filename, original_filename,
                             file_size, width, height, success, duplicate_of)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, NULL)""",
                            (post_id, f"rebuilt://{fp.name}", content_hash, fp.name,
                             fp.name, size, width, height),
                        )
                        counts = post_counts.setdefault(post_id, [0, 0])
                        counts[0] += 1
                    else:
                        conn.execute(
                            """INSERT INTO downloaded_videos
                            (post_id, video_url, content_hash, filename, original_filename,
                             file_size, duration, success, duplicate_of)
                            VALUES (?, ?, ?, ?, ?, ?, NULL, 1, NULL)""",
                            (post_id, f"rebuilt://{fp.name}", content_hash, fp.name,
                             fp.name, size),
                        )
                        counts = post_counts.setdefault(post_id, [0, 0])
                        counts[1] += 1
                for post_id, (images, videos) in post_counts.items():
                    conn.execute(
                        """INSERT INTO processed_posts
                        (post_id, has_images, has_videos, image_count, video_count, post_type, is_complete)
                        VALUES (?, ?, ?, ?, ?, 'rebuilt', 1)""",
                        (post_id, bool(images), bool(videos), images, videos),
                    )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        self._log("INFO", f"✅ Rebuild complete. {len(staged)} valid files indexed.")

    # ── Teardown ─────────────────────────────────────────────────

    def close(self) -> None:
        if self._downloader is not None:
            self._downloader.close()
            self._downloader = None
        self.db.close()
