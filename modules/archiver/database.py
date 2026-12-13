"""
Archiver database — SQLite for downloaded images, videos, text, and posts.

The schema is migrated in place when new fields are needed. This
connection is shared by the media worker threads, so every database
operation is guarded by a reentrant lock.
"""

import logging
import sqlite3
import threading
from functools import wraps
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


def _synchronized(method):
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


class ArchiverDatabase:
    """Manages the SQLite database for the Archiver module."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._lock = threading.RLock()
        self._conn: Optional[sqlite3.Connection] = None
        self._init_tables()

    # ── Connection lifecycle ─────────────────────────────────────

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "ArchiverDatabase":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # ── Schema ───────────────────────────────────────────────────

    def _init_tables(self) -> None:
        c = self.conn.cursor()

        c.execute("""
            CREATE TABLE IF NOT EXISTS downloaded_images (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id TEXT NOT NULL,
                image_url TEXT NOT NULL UNIQUE,
                content_hash TEXT,
                filename TEXT NOT NULL,
                original_filename TEXT,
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
                original_filename TEXT,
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
                post_date TEXT,
                is_complete BOOLEAN DEFAULT 1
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

    def _migrate(self, cursor: sqlite3.Cursor) -> None:
        """Add any columns that older DBs are missing. Idempotent."""
        _add_missing_columns(cursor, "downloaded_images", [
            ("content_hash", "TEXT"),
            ("width", "INTEGER"),
            ("height", "INTEGER"),
            ("duplicate_of", "TEXT"),
            ("original_filename", "TEXT"),
        ])
        _add_missing_columns(cursor, "downloaded_videos", [
            ("duplicate_of", "TEXT"),
            ("original_filename", "TEXT"),
        ])
        _add_missing_columns(cursor, "processed_posts", [
            ("post_type", "TEXT"),
            ("has_videos", "BOOLEAN DEFAULT 0"),
            ("video_count", "INTEGER DEFAULT 0"),
            ("post_date", "TEXT"),
            ("is_complete", "BOOLEAN DEFAULT 1"),
        ])
        _add_missing_columns(cursor, "failed_downloads", [
            ("media_type", "TEXT"),
        ])
        _add_missing_columns(cursor, "post_text", [
            ("post_date", "TEXT"),
        ])

    # ── Query helpers ────────────────────────────────────────────

    @_synchronized
    def is_post_processed(self, post_id: str) -> bool:
        c = self.conn.cursor()
        c.execute(
            "SELECT 1 FROM processed_posts WHERE post_id = ? AND is_complete = 1",
            (post_id,),
        )
        return c.fetchone() is not None

    @_synchronized
    def is_image_downloaded(self, image_url: str) -> bool:
        c = self.conn.cursor()
        c.execute(
            "SELECT 1 FROM downloaded_images WHERE image_url = ? AND success = 1",
            (image_url,),
        )
        return c.fetchone() is not None

    @_synchronized
    def is_video_downloaded(self, video_url: str) -> bool:
        c = self.conn.cursor()
        c.execute(
            "SELECT 1 FROM downloaded_videos WHERE video_url = ? AND success = 1",
            (video_url,),
        )
        return c.fetchone() is not None

    @_synchronized
    def is_duplicate_by_hash(
        self, content_hash: str, media_type: str = "image"
    ) -> Optional[str]:
        c = self.conn.cursor()
        table = "downloaded_videos" if media_type == "video" else "downloaded_images"
        c.execute(
            f"SELECT filename FROM {table} WHERE content_hash = ? AND success = 1",
            (content_hash,),
        )
        row = c.fetchone()
        return row[0] if row else None

    @_synchronized
    def record_download(
        self,
        post_id: str,
        media_url: str,
        filename: str,
        file_size: int,
        content_hash: str,
        media_type: str = "image",
        width: Optional[int] = None,
        height: Optional[int] = None,
        duration: Optional[int] = None,
        post_url: Optional[str] = None,
        duplicate_of: Optional[str] = None,
        original_filename: Optional[str] = None,
    ) -> None:
        c = self.conn.cursor()
        if media_type == "video":
            c.execute("""
                INSERT OR REPLACE INTO downloaded_videos
                (post_id, video_url, content_hash, filename, original_filename,
                 file_size, duration, success, duplicate_of)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
            """, (post_id, media_url, content_hash, filename, original_filename,
                  file_size, duration, duplicate_of))
            c.execute(
                "INSERT OR REPLACE INTO processed_posts (post_id, has_videos, is_complete) VALUES (?, 1, 0)",
                (post_id,),
            )
        else:
            c.execute("""
                INSERT OR REPLACE INTO downloaded_images
                (post_id, image_url, content_hash, filename, original_filename,
                 file_size, width, height, success, duplicate_of)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """, (post_id, media_url, content_hash, filename, original_filename,
                  file_size, width, height, duplicate_of))
            c.execute(
                "INSERT OR REPLACE INTO processed_posts (post_id, has_images, is_complete) VALUES (?, 1, 0)",
                (post_id,),
            )
        self.conn.commit()

    @_synchronized
    def record_post_processed(
        self,
        post_id: str,
        has_images: bool = False,
        has_videos: bool = False,
        image_count: int = 0,
        video_count: int = 0,
        post_type: Optional[str] = None,
        post_date: str = "",
    ) -> None:
        c = self.conn.cursor()
        c.execute("""
            INSERT OR REPLACE INTO processed_posts
            (post_id, has_images, has_videos, image_count, video_count, post_type, post_date, is_complete)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1)
        """, (post_id, has_images, has_videos, image_count, video_count, post_type, post_date))
        self.conn.commit()

    @_synchronized
    def record_failed_download(
        self,
        post_id: str,
        media_url: str,
        error_message: str,
        media_type: str = "image",
    ) -> None:
        c = self.conn.cursor()
        c.execute("""
            INSERT INTO failed_downloads (post_id, media_url, media_type, error_message)
            VALUES (?, ?, ?, ?)
        """, (post_id, media_url, media_type, error_message))
        self.conn.commit()

    @_synchronized
    def save_post_text(
        self,
        post_id: str,
        title: str,
        body: str,
        caption: str,
        tags: str,
        post_url: str,
        post_date: str = "",
    ) -> None:
        c = self.conn.cursor()
        c.execute("""
            INSERT OR REPLACE INTO post_text
            (post_id, title, body, caption, tags, post_url, post_date)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (post_id, title, body, caption, tags, post_url, post_date))
        self.conn.commit()

    @_synchronized
    def get_status(self) -> dict:
        c = self.conn.cursor()

        def count(sql: str, *args) -> int:
            c.execute(sql, args)
            return c.fetchone()[0]

        return {
            "total_images": count("SELECT COUNT(*) FROM downloaded_images WHERE success = 1"),
            "total_videos": count("SELECT COUNT(*) FROM downloaded_videos WHERE success = 1"),
            "img_posts": count("SELECT COUNT(DISTINCT post_id) FROM downloaded_images WHERE success = 1"),
            "vid_posts": count("SELECT COUNT(DISTINCT post_id) FROM downloaded_videos WHERE success = 1"),
            "total_processed": count("SELECT COUNT(*) FROM processed_posts WHERE is_complete = 1"),
            "img_bytes": count("SELECT COALESCE(SUM(file_size), 0) FROM downloaded_images WHERE success = 1"),
            "vid_bytes": count("SELECT COALESCE(SUM(file_size), 0) FROM downloaded_videos WHERE success = 1"),
            "failed_count": count("SELECT COUNT(*) FROM failed_downloads"),
        }

    @_synchronized
    def clear_processed_posts(self) -> None:
        c = self.conn.cursor()
        c.execute("DELETE FROM processed_posts")
        self.conn.commit()


def _add_missing_columns(
    cursor: sqlite3.Cursor,
    table: str,
    columns: list[tuple[str, str]],
) -> None:
    """Add any of `columns` that `table` is missing. Idempotent."""
    cursor.execute(f"PRAGMA table_info({table})")
    existing = {row[1] for row in cursor.fetchall()}
    for name, typedef in columns:
        if name not in existing:
            logger.info("Migrating DB: adding %s.%s", table, name)
            cursor.execute(f"ALTER TABLE {table} ADD COLUMN {name} {typedef}")
