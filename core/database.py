"""
Unified SQLite database for TCM Modular.
Thread-local connections, WAL mode, auto-migration.
Ported from v0.4.0.
"""

import logging
import sqlite3
import threading
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class Database:
    """Manages the SQLite database with thread-local connections."""

    _local = threading.local()

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._main_conn: Optional[sqlite3.Connection] = None

    @property
    def conn(self) -> sqlite3.Connection:
        if threading.current_thread() is threading.main_thread():
            if self._main_conn is None:
                self._main_conn = self._create_connection()
            return self._main_conn
        if not hasattr(self._local, 'conn') or self._local.conn is None:
            self._local.conn = self._create_connection()
        return self._local.conn

    def _create_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def close(self):
        if self._main_conn:
            self._main_conn.close()
            self._main_conn = None
        if hasattr(self._local, 'conn') and self._local.conn:
            self._local.conn.close()
            self._local.conn = None

    def init_tables(self):
        c = self.conn.cursor()

        c.execute("""CREATE TABLE IF NOT EXISTS downloaded_images (
            id INTEGER PRIMARY KEY AUTOINCREMENT, post_id TEXT NOT NULL,
            image_url TEXT NOT NULL UNIQUE, post_url TEXT, content_hash TEXT,
            filename TEXT NOT NULL, downloaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            file_size INTEGER, width INTEGER, height INTEGER, success BOOLEAN DEFAULT 1)""")

        c.execute("""CREATE TABLE IF NOT EXISTS downloaded_videos (
            id INTEGER PRIMARY KEY AUTOINCREMENT, post_id TEXT NOT NULL,
            video_url TEXT NOT NULL UNIQUE, post_url TEXT, content_hash TEXT,
            filename TEXT NOT NULL, downloaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            file_size INTEGER, duration INTEGER, success BOOLEAN DEFAULT 1)""")

        c.execute("""CREATE TABLE IF NOT EXISTS post_text (
            post_id TEXT PRIMARY KEY, title TEXT, body TEXT, caption TEXT,
            tags TEXT, post_url TEXT, reblogged_from TEXT, note_count INTEGER,
            saved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")

        c.execute("""CREATE TABLE IF NOT EXISTS processed_posts (
            post_id TEXT PRIMARY KEY, processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            has_images BOOLEAN DEFAULT 0, has_videos BOOLEAN DEFAULT 0,
            image_count INTEGER DEFAULT 0, video_count INTEGER DEFAULT 0,
            post_type TEXT, note_count INTEGER DEFAULT 0, post_url TEXT)""")

        c.execute("""CREATE TABLE IF NOT EXISTS failed_downloads (
            id INTEGER PRIMARY KEY AUTOINCREMENT, post_id TEXT NOT NULL,
            media_url TEXT NOT NULL, media_type TEXT, error_message TEXT,
            failed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")

        c.execute("""CREATE TABLE IF NOT EXISTS uploads (
            id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT, sha256 TEXT UNIQUE,
            status TEXT DEFAULT 'queued', caption TEXT, tags TEXT,
            added TIMESTAMP DEFAULT CURRENT_TIMESTAMP, uploaded TIMESTAMP)""")

        c.execute("""CREATE TABLE IF NOT EXISTS scraped_images (
            id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT, sha256 TEXT UNIQUE,
            source TEXT, url TEXT, keyword TEXT, added TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")

        c.execute("CREATE INDEX IF NOT EXISTS idx_img_post_id ON downloaded_images(post_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_img_hash ON downloaded_images(content_hash)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_vid_post_id ON downloaded_videos(post_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_vid_hash ON downloaded_videos(content_hash)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_uploads_sha256 ON uploads(sha256)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_scraped_sha256 ON scraped_images(sha256)")

        self._migrate(c)
        self.conn.commit()

    def _migrate(self, cursor):
        cursor.execute("PRAGMA table_info(downloaded_images)")
        columns = [col[1] for col in cursor.fetchall()]
        for col, typedef in [("content_hash", "TEXT"), ("width", "INTEGER"), ("height", "INTEGER"), ("post_url", "TEXT")]:
            if col not in columns:
                cursor.execute(f"ALTER TABLE downloaded_images ADD COLUMN {col} {typedef}")

        cursor.execute("PRAGMA table_info(downloaded_videos)")
        columns = [col[1] for col in cursor.fetchall()]
        for col, typedef in [("content_hash", "TEXT"), ("post_url", "TEXT")]:
            if col not in columns:
                cursor.execute(f"ALTER TABLE downloaded_videos ADD COLUMN {col} {typedef}")

        cursor.execute("PRAGMA table_info(processed_posts)")
        columns = [col[1] for col in cursor.fetchall()]
        for col in ["post_type", "has_videos BOOLEAN DEFAULT 0", "video_count INTEGER DEFAULT 0",
                     "note_count INTEGER DEFAULT 0", "post_url TEXT"]:
            col_name = col.split()[0]
            if col_name not in columns:
                cursor.execute(f"ALTER TABLE processed_posts ADD COLUMN {col}")

        cursor.execute("PRAGMA table_info(post_text)")
        columns = [col[1] for col in cursor.fetchall()]
        for col, typedef in [("reblogged_from", "TEXT"), ("note_count", "INTEGER")]:
            if col not in columns:
                cursor.execute(f"ALTER TABLE post_text ADD COLUMN {col} {typedef}")

    # --- Archiver helpers ---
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
        table = "downloaded_videos" if media_type == "video" else "downloaded_images"
        c.execute(f"SELECT filename FROM {table} WHERE content_hash = ? AND success = 1", (content_hash,))
        row = c.fetchone()
        return row[0] if row else None

    def record_download(self, post_id: str, media_url: str, filename: str,
                        file_size: int, content_hash: str, media_type: str = "image",
                        width: int = None, height: int = None, duration: int = None,
                        post_url: str = None):
        c = self.conn.cursor()
        if media_type == "video":
            c.execute("INSERT OR REPLACE INTO downloaded_videos (post_id, video_url, post_url, content_hash, filename, file_size, duration, success) VALUES (?,?,?,?,?,?,?,1)",
                      (post_id, media_url, post_url, content_hash, filename, file_size, duration))
            c.execute("INSERT OR REPLACE INTO processed_posts (post_id, has_videos) VALUES (?,1)", (post_id,))
        else:
            c.execute("INSERT OR REPLACE INTO downloaded_images (post_id, image_url, post_url, content_hash, filename, file_size, width, height, success) VALUES (?,?,?,?,?,?,?,?,1)",
                      (post_id, media_url, post_url, content_hash, filename, file_size, width, height))
            c.execute("INSERT OR REPLACE INTO processed_posts (post_id, has_images) VALUES (?,1)", (post_id,))
        self.conn.commit()

    def get_post_url_for_image(self, filename: str) -> Optional[str]:
        c = self.conn.cursor()
        c.execute("SELECT post_url FROM downloaded_images WHERE filename = ?", (filename,))
        row = c.fetchone()
        return row[0] if row and row[0] else None

    def record_post_processed(self, post_id: str, has_images: bool = False, has_videos: bool = False,
                              image_count: int = 0, video_count: int = 0, post_type: str = None,
                              note_count: int = 0, post_url: str = None):
        c = self.conn.cursor()
        c.execute("INSERT OR REPLACE INTO processed_posts (post_id, has_images, has_videos, image_count, video_count, post_type, note_count, post_url) VALUES (?,?,?,?,?,?,?,?)",
                  (post_id, has_images, has_videos, image_count, video_count, post_type, note_count, post_url))
        self.conn.commit()

    def record_failed_download(self, post_id: str, media_url: str, error_message: str, media_type: str = "image"):
        c = self.conn.cursor()
        c.execute("INSERT INTO failed_downloads (post_id, media_url, media_type, error_message) VALUES (?,?,?,?)",
                  (post_id, media_url, media_type, error_message))
        self.conn.commit()

    def save_post_text(self, post_id: str, title: str, body: str, caption: str, tags: str,
                       post_url: str, reblogged_from: str = "", note_count: int = 0):
        c = self.conn.cursor()
        c.execute("INSERT OR REPLACE INTO post_text (post_id, title, body, caption, tags, post_url, reblogged_from, note_count) VALUES (?,?,?,?,?,?,?,?)",
                  (post_id, title, body, caption, tags, post_url, reblogged_from, note_count))
        self.conn.commit()

    # --- Upload helpers ---
    def is_file_queued(self, sha256_hash: str) -> bool:
        c = self.conn.cursor()
        c.execute("SELECT 1 FROM uploads WHERE sha256 = ?", (sha256_hash,))
        return c.fetchone() is not None

    def register_upload(self, filename: str, sha256_hash: str):
        c = self.conn.cursor()
        c.execute("INSERT INTO uploads (filename, sha256, status, added) VALUES (?,?,'queued',CURRENT_TIMESTAMP)", (filename, sha256_hash))
        self.conn.commit()

    def mark_uploaded(self, filename: str):
        c = self.conn.cursor()
        c.execute("UPDATE uploads SET status='uploaded', uploaded=CURRENT_TIMESTAMP WHERE filename = ?", (filename,))
        self.conn.commit()

    def get_queued_files(self) -> list:
        c = self.conn.cursor()
        c.execute("SELECT id, filename FROM uploads WHERE status='queued' ORDER BY id")
        return c.fetchall()

    def get_upload_status(self) -> dict:
        c = self.conn.cursor()
        c.execute("SELECT status, COUNT(*) FROM uploads GROUP BY status")
        rows = c.fetchall()
        status = {"queued": 0, "uploaded": 0, "skipped": 0}
        for row in rows:
            status[row[0]] = row[1]
        status["total"] = sum(status.values())
        return status

    def clear_queue(self):
        c = self.conn.cursor()
        c.execute("DELETE FROM uploads WHERE status='queued'")
        self.conn.commit()

    # --- Scraper helpers ---
    def is_scraped(self, sha256_hash: str) -> bool:
        c = self.conn.cursor()
        c.execute("SELECT 1 FROM scraped_images WHERE sha256 = ?", (sha256_hash,))
        return c.fetchone() is not None

    def record_scrape(self, filename: str, sha256_hash: str, source: str, url: str, keyword: str):
        c = self.conn.cursor()
        c.execute("INSERT INTO scraped_images (filename, sha256, source, url, keyword, added) VALUES (?,?,?,?,?,CURRENT_TIMESTAMP)",
                  (filename, sha256_hash, source, url, keyword))
        self.conn.commit()

    # --- Status ---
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
            "img_bytes": count("SELECT COALESCE(SUM(file_size),0) FROM downloaded_images WHERE success = 1"),
            "vid_bytes": count("SELECT COALESCE(SUM(file_size),0) FROM downloaded_videos WHERE success = 1"),
            "failed_count": count("SELECT COUNT(*) FROM failed_downloads"),
        }

    def clear_processed_posts(self):
        c = self.conn.cursor()
        c.execute("DELETE FROM processed_posts")
        self.conn.commit()