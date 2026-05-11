"""
Scraper service — pure scraping logic for Reddit and Google Images.
No PySide6 dependency. Uses requests + icrawler with rate limiting.
"""

import logging
import os
import shutil
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests

from core.config import get_config
from core.database import Database

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}

REDDIT_SORTS = [
    ("hot", None), ("new", None), ("rising", None),
    ("top", "week"), ("top", "month"), ("top", "year"), ("top", "all"),
]


class ScraperService:
    """Scrapes Reddit and Google Images for content."""

    def __init__(self, download_dir: str, db: Database = None):
        self.download_dir = Path(download_dir)
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.temp_dir = self.download_dir / "temp_google"
        self.temp_dir.mkdir(exist_ok=True)
        self.db = db

        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "TumblrContentManager/0.3.5"
        })

        self.total_downloaded = 0
        self.total_skipped = 0
        self.total_errors = 0

        # Reddit rate limiting
        self._reddit_requests = 0
        self._reddit_reset_time = 0

    # ── Rate limiting ───────────────────────────────────────────

    def _respect_reddit_rate_limit(self):
        """Wait if approaching Reddit's rate limit (~60 req/min)."""
        current = time.time()

        if current - self._reddit_reset_time > 60:
            self._reddit_requests = 0
            self._reddit_reset_time = current

        self._reddit_requests += 1

        if self._reddit_requests >= 55:
            wait_time = 60 - (current - self._reddit_reset_time)
            if wait_time > 0:
                logger.info(f"Reddit rate limit approaching, waiting {wait_time:.1f}s...")
                time.sleep(wait_time)
                self._reddit_requests = 0
                self._reddit_reset_time = time.time()

    # ── Dedup helpers ───────────────────────────────────────────

    @staticmethod
    def _hash_file(filepath: Path) -> str:
        import hashlib
        h = hashlib.sha256()
        with open(filepath, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()

    @staticmethod
    def _hash_bytes(data: bytes) -> str:
        import hashlib
        return hashlib.sha256(data).hexdigest()

    def _already_downloaded(self, filehash: str) -> bool:
        return self.db and self.db.is_scraped(filehash)

    # ── Download ────────────────────────────────────────────────

    def _download_image(self, url: str, keyword: str, source: str, index: int) -> bool:
        """Download a single image. Returns True if new image saved."""
        try:
            ext = os.path.splitext(urlparse(url).path)[1].lower()
            if ext not in SUPPORTED_EXTENSIONS:
                ext = ".jpg"

            response = self.session.get(url, timeout=10, headers={
                "User-Agent": "Mozilla/5.0 (compatible; image-scraper/1.0)"
            })
            response.raise_for_status()

            content = response.content
            filehash = self._hash_bytes(content)

            if self._already_downloaded(filehash):
                logger.info("    [skip] duplicate")
                self.total_skipped += 1
                return False

            safe_kw = keyword.replace(" ", "_").lower()
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{safe_kw}_{source}_{ts}_{index}{ext}"
            filepath = self.download_dir / filename

            with open(filepath, "wb") as f:
                f.write(content)

            if self.db:
                self.db.record_scrape(filename, filehash, source, url, keyword)

            logger.info(f"    [saved] {filename}")
            self.total_downloaded += 1
            return True

        except Exception as e:
            logger.error(f"    [error] {url} — {e}")
            self.total_errors += 1
            return False

    # ── Reddit: Subreddit ───────────────────────────────────────

    def fetch_reddit_subreddit(self, subreddit: str, keyword: str, images_per_sort: int = 25) -> int:
        """Scrape a subreddit across all sort types. Returns count of new images."""
        total = 0

        for sort, timeframe in REDDIT_SORTS:
            self._respect_reddit_rate_limit()

            label = f"{sort}/{timeframe}" if timeframe else sort
            logger.info(f"    r/{subreddit} [{label}]...")

            url = f"https://www.reddit.com/r/{subreddit}/{sort}.json?limit={images_per_sort}"
            if timeframe:
                url += f"&t={timeframe}"

            try:
                response = self.session.get(url, timeout=10)
                response.raise_for_status()
                posts = response.json()["data"]["children"]
            except Exception as e:
                logger.error(f"      [error] {e}")
                continue

            count = 0
            for i, post in enumerate(posts):
                post_url = post["data"].get("url", "")
                ext = os.path.splitext(urlparse(post_url).path)[1].lower()
                if ext in SUPPORTED_EXTENSIONS:
                    if self._download_image(post_url, keyword, f"reddit_{subreddit}_{sort}", i):
                        count += 1
                    time.sleep(1)

            logger.info(f"      → {count} new image(s)")
            total += count
            time.sleep(1)

        return total

    # ── Reddit: Search ──────────────────────────────────────────

    def fetch_reddit_search(self, keyword: str, images_per_sort: int = 25) -> int:
        """Search all of Reddit for a keyword. Returns count of new images."""
        total = 0

        for sort, timeframe in REDDIT_SORTS:
            self._respect_reddit_rate_limit()

            label = f"{sort}/{timeframe}" if timeframe else sort
            logger.info(f"    Reddit search '{keyword}' [{label}]...")

            url = (f"https://www.reddit.com/search.json?q={requests.utils.quote(keyword)}"
                   f"&type=link&sort={sort}&limit={images_per_sort}")
            if timeframe:
                url += f"&t={timeframe}"

            try:
                response = self.session.get(url, timeout=10)
                response.raise_for_status()
                posts = response.json()["data"]["children"]
            except Exception as e:
                logger.error(f"      [error] {e}")
                continue

            count = 0
            for i, post in enumerate(posts):
                post_url = post["data"].get("url", "")
                ext = os.path.splitext(urlparse(post_url).path)[1].lower()
                if ext in SUPPORTED_EXTENSIONS:
                    if self._download_image(post_url, keyword, f"reddit_search_{sort}", i):
                        count += 1
                    time.sleep(1)

            logger.info(f"      → {count} new image(s)")
            total += count
            time.sleep(1)

        return total

    # ── Google Images ───────────────────────────────────────────

    def fetch_google_images(self, keyword: str, max_images: int = 25) -> int:
        """Scrape Google Images via icrawler. Returns count of new images."""
        # Clear temp directory
        for f in os.listdir(self.temp_dir):
            try:
                os.remove(self.temp_dir / f)
            except Exception:
                pass

        try:
            from icrawler.builtin import GoogleImageCrawler
            crawler = GoogleImageCrawler(storage={"root_path": str(self.temp_dir)})
            crawler.crawl(keyword=keyword, max_num=max_images)
        except Exception as e:
            logger.error(f"      [error] Google crawl failed — {e}")
            return 0

        count = 0
        for i, fname in enumerate(os.listdir(self.temp_dir)):
            src = self.temp_dir / fname
            if not src.is_file():
                continue

            ext = os.path.splitext(fname)[1].lower()
            if ext not in SUPPORTED_EXTENSIONS:
                src.unlink()
                continue

            filehash = self._hash_file(src)
            if self._already_downloaded(filehash):
                logger.info("      [skip] duplicate")
                src.unlink()
                self.total_skipped += 1
                continue

            safe_kw = keyword.replace(" ", "_").lower()
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{safe_kw}_google_{ts}_{i}{ext}"
            dest = self.download_dir / filename
            shutil.move(str(src), str(dest))

            if self.db:
                self.db.record_scrape(filename, filehash, "google", "", keyword)

            logger.info(f"      [saved] {filename}")
            count += 1
            self.total_downloaded += 1

        logger.info(f"      → {count} new image(s)")
        return count

    # ── Full run ────────────────────────────────────────────────

    def run_all(
        self,
        keywords: list,
        subreddits: list,
        images_per_sort: int = 25,
        google_per_keyword: int = 25,
        use_reddit_subreddits: bool = True,
        use_reddit_search: bool = True,
        use_google: bool = True,
    ) -> int:
        """Run all enabled scrapers for all keywords. Returns total new images."""
        grand_total = 0

        for ki, keyword in enumerate(keywords):
            logger.info(f"[{ki + 1}/{len(keywords)}] Keyword: '{keyword}'")
            keyword_total = 0

            if use_reddit_subreddits and subreddits:
                for subreddit in subreddits:
                    keyword_total += self.fetch_reddit_subreddit(subreddit, keyword, images_per_sort)

            if use_reddit_search:
                keyword_total += self.fetch_reddit_search(keyword, images_per_sort)

            if use_google:
                keyword_total += self.fetch_google_images(keyword, google_per_keyword)

            logger.info(f"  ✓ '{keyword}' complete — {keyword_total} new image(s)")
            grand_total += keyword_total

        logger.info(f"All done! {grand_total} new image(s) total.")
        return grand_total

    # ── Cleanup ─────────────────────────────────────────────────

    def cleanup_temp(self):
        """Delete temporary Google Images folder."""
        if self.temp_dir and self.temp_dir.exists():
            try:
                shutil.rmtree(self.temp_dir)
            except Exception:
                pass

    def close(self):
        self.session.close()
        self.cleanup_temp()