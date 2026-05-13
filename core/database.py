"""
SQLite database layer — extracted from SmartTumblrDownloader.
Each instance manages its own connection (created per thread).
"""

import logging
import sqlite3
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class Database:
    """Manages the SQLite database for the downloader."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(
                str(self.db_path), check_same_thread=False
            )
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
        return self._conn

    def close(self):
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def init_tables(self):
        c = self.conn.cursor()

        c.execute("""
            CREATE TABLE IF NOT EXISTS downloaded_images (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id TEXT NOT NULL,
                image_url TEXT NOT NULL UNIQUE,
                content_hash TEXT,
                filename TEXT NOT NULL,
                downloaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                file_size INTEGER,
                width INTEGER,
                height INTEGER,
                success BOOLEAN DEFAULT 1,
                duplicate_of TEXT
            )
        """)

        c.execute("""
            CREATE TABLE IF NOT EXISTS downloaded_videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id TEXT NOT NULL,
                video_url TEXT NOT NULL UNIQUE,
                content_hash TEXT,
                filename TEXT NOT NULL,
                downloaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                file_size INTEGER,
                duration INTEGER,
                success BOOLEAN DEFAULT 1,
                duplicate_of TEXT
            )
        """)

        c.execute("""
            CREATE TABLE IF NOT EXISTS post_text (
                post_id TEXT PRIMARY KEY,
                title TEXT,
                body TEXT,
                caption TEXT,
                tags TEXT,
                post_url TEXT,
                post_date TEXT,
                saved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        c.execute("""
            CREATE TABLE IF NOT EXISTS processed_posts (
                post_id TEXT PRIMARY KEY,
                processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                has_images BOOLEAN DEFAULT 0,
                has_videos BOOLEAN DEFAULT 0,
                image_count INTEGER DEFAULT 0,
                video_count INTEGER DEFAULT 0,
                post_type TEXT,
                post_date TEXT
            )
        """)

        c.execute("""
            CREATE TABLE IF NOT EXISTS failed_downloads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id TEXT NOT NULL,
                media_url TEXT NOT NULL,
                media_type TEXT,
                error_message TEXT,
                failed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        c.execute("CREATE INDEX IF NOT EXISTS idx_img_post_id ON downloaded_images(post_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_img_hash ON downloaded_images(content_hash)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_vid_post_id ON downloaded_videos(post_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_vid_hash ON downloaded_videos(content_hash)")

        self._migrate(c)
        self.conn.commit()

    def _migrate(self, cursor):
        cursor.execute("PRAGMA table_info(downloaded_images)")
        columns = [col[1] for col in cursor.fetchall()]
        for col, typedef in [
            ("content_hash", "TEXT"),
            ("width", "INTEGER"),
            ("height", "INTEGER"),
            ("duplicate_of", "TEXT"),
        ]:
            if col not in columns:
                logger.info(f"Migrating DB: adding downloaded_images.{col}")
                cursor.execute(f"ALTER TABLE downloaded_images ADD COLUMN {col} {typedef}")

        cursor.execute("PRAGMA table_info(downloaded_videos)")
        columns = [col[1] for col in cursor.fetchall()]
        if "duplicate_of" not in columns:
            logger.info("Migrating DB: adding downloaded_videos.duplicate_of")
            cursor.execute("ALTER TABLE downloaded_videos ADD COLUMN duplicate_of TEXT")

        cursor.execute("PRAGMA table_info(processed_posts)")
        columns = [col[1] for col in cursor.fetchall()]
        for col in [
            "post_type",
            "has_videos BOOLEAN DEFAULT 0",
            "video_count INTEGER DEFAULT 0",
            "post_date TEXT",
        ]:
            col_name = col.split()[0]
            if col_name not in columns:
                logger.info(f"Migrating DB: adding processed_posts.{col_name}")
                cursor.execute(f"ALTER TABLE processed_posts ADD COLUMN {col}")

        cursor.execute("PRAGMA table_info(failed_downloads)")
        columns = [col[1] for col in cursor.fetchall()]
        if "media_type" not in columns:
            logger.info("Migrating DB: adding failed_downloads.media_type")
            cursor.execute("ALTER TABLE failed_downloads ADD COLUMN media_type TEXT")

        cursor.execute("PRAGMA table_info(post_text)")
        columns = [col[1] for col in cursor.fetchall()]
        if "post_date" not in columns:
            logger.info("Migrating DB: adding post_text.post_date")
            cursor.execute("ALTER TABLE post_text ADD COLUMN post_date TEXT")

    # ── Query helpers ────────────────────────────────────────────

    def is_post_processed(self, post_id: str) -> bool:
        c = self.conn.cursor()
        c.execute("SELECT 1 FROM processed_posts WHERE post_id = ?", (post_id,))
        return c.fetchone() is not None

    def is_image_downloaded(self, image_url: str) -> bool:
        c = self.conn.cursor()
        c.execute("SELECT 1 FROM downloaded_images WHERE image_url = ? AND success = 1", (image_url,))
        return c.fetchone() is not None

    def is_video_downloaded(self, video_url: str) -> bool:
        c = self.conn.cursor()
        c.execute("SELECT 1 FROM downloaded_videos WHERE video_url = ? AND success = 1", (video_url,))
        return c.fetchone() is not None

    def is_duplicate_by_hash(self, content_hash: str, media_type: str = "image") -> Optional[str]:
        c = self.conn.cursor()
        if media_type == "video":
            c.execute("SELECT filename FROM downloaded_videos WHERE content_hash = ? AND success = 1", (content_hash,))
        else:
            c.execute("SELECT filename FROM downloaded_images WHERE content_hash = ? AND success = 1", (content_hash,))
        row = c.fetchone()
        return row[0] if row else None

    def record_download(
        self, post_id: str, media_url: str, filename: str,
        file_size: int, content_hash: str, media_type: str = "image",
        width: int = None, height: int = None, duration: int = None,
        post_url: str = None, duplicate_of: str = None,
    ):
        c = self.conn.cursor()
        if media_type == "video":
            c.execute("""
                INSERT OR REPLACE INTO downloaded_videos
                (post_id, video_url, content_hash, filename, file_size, duration, success, duplicate_of)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            """, (post_id, media_url, content_hash, filename, file_size, duration, duplicate_of))
            c.execute("INSERT OR REPLACE INTO processed_posts (post_id, has_videos) VALUES (?, 1)", (post_id,))
        else:
            c.execute("""
                INSERT OR REPLACE INTO downloaded_images
                (post_id, image_url, content_hash, filename, file_size, width, height, success, duplicate_of)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
            """, (post_id, media_url, content_hash, filename, file_size, width, height, duplicate_of))
            c.execute("INSERT OR REPLACE INTO processed_posts (post_id, has_images) VALUES (?, 1)", (post_id,))
        self.conn.commit()

    def record_post_processed(
        self, post_id: str, has_images: bool = False,
        has_videos: bool = False, image_count: int = 0,
        video_count: int = 0, post_type: str = None,
        post_date: str = "",
    ):
        c = self.conn.cursor()
        c.execute("""
            INSERT OR REPLACE INTO processed_posts
            (post_id, has_images, has_videos, image_count, video_count, post_type, post_date)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (post_id, has_images, has_videos, image_count, video_count, post_type, post_date))
        self.conn.commit()

    def record_failed_download(
        self, post_id: str, media_url: str,
        error_message: str, media_type: str = "image",
    ):
        c = self.conn.cursor()
        c.execute("""
            INSERT INTO failed_downloads (post_id, media_url, media_type, error_message)
            VALUES (?, ?, ?, ?)
        """, (post_id, media_url, media_type, error_message))
        self.conn.commit()

    def save_post_text(
        self, post_id: str, title: str, body: str,
        caption: str, tags: str, post_url: str,
        post_date: str = "",
    ):
        c = self.conn.cursor()
        c.execute("""
            INSERT OR REPLACE INTO post_text
            (post_id, title, body, caption, tags, post_url, post_date)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (post_id, title, body, caption, tags, post_url, post_date))
        self.conn.commit()

    def get_duplicate_info(self, filename: str) -> Optional[str]:
        """Return duplicate_of info for a given filename."""
        c = self.conn.cursor()
        c.execute("SELECT duplicate_of FROM downloaded_images WHERE filename = ?", (filename,))
        row = c.fetchone()
        if row and row["duplicate_of"]:
            return row["duplicate_of"]
        c.execute("SELECT duplicate_of FROM downloaded_videos WHERE filename = ?", (filename,))
        row = c.fetchone()
        if row and row["duplicate_of"]:
            return row["duplicate_of"]
        return None

    def get_status(self) -> dict:
        c = self.conn.cursor()

        def count(sql, *args):
            c.execute(sql, args)
            return c.fetchone()[0]

        return {
            "total_images": count("SELECT COUNT(*) FROM downloaded_images WHERE success = 1"),
            "total_videos": count("SELECT COUNT(*) FROM downloaded_videos WHERE success = 1"),
            "img_posts": count("SELECT COUNT(DISTINCT post_id) FROM downloaded_images WHERE success = 1"),
            "vid_posts": count("SELECT COUNT(DISTINCT post_id) FROM downloaded_videos WHERE success = 1"),
            "total_processed": count("SELECT COUNT(*) FROM processed_posts"),
            "img_bytes": count("SELECT COALESCE(SUM(file_size), 0) FROM downloaded_images WHERE success = 1"),
            "vid_bytes": count("SELECT COALESCE(SUM(file_size), 0) FROM downloaded_videos WHERE success = 1"),
            "failed_count": count("SELECT COUNT(*) FROM failed_downloads"),
        }

    def clear_processed_posts(self):
        c = self.conn.cursor()
        c.execute("DELETE FROM processed_posts")
        self.conn.commit()