"""
Publisher-specific database layer.
Standalone — no dependency on core database.
Manages its own SQLite connection and publisher tables.
"""

import logging
import sqlite3
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class PublisherDatabase:
    """Standalone database manager for the Publisher module."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None

    @property
    def conn(self) -> sqlite3.Connection:
        """Lazily create and return a connection for the current thread."""
        if self._conn is None:
            self._conn = sqlite3.connect(
                str(self.db_path), check_same_thread=False
            )
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
        return self._conn

    def close(self):
        """Close the connection."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def init_tables(self):
        """Create publisher tables if they don't exist."""
        c = self.conn.cursor()

        c.execute("""
            CREATE TABLE IF NOT EXISTS publisher_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                file_hash TEXT UNIQUE NOT NULL,
                status TEXT DEFAULT 'queued',
                queued_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                uploaded_at TIMESTAMP,
                caption TEXT,
                tags TEXT
            )
        """)

        c.execute("""
            CREATE TABLE IF NOT EXISTS publisher_uploaded (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                file_hash TEXT UNIQUE NOT NULL,
                uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                post_url TEXT
            )
        """)

        c.execute("""
            CREATE TABLE IF NOT EXISTS publisher_skipped (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                file_hash TEXT UNIQUE NOT NULL,
                reason TEXT,
                skipped_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_pub_queue_hash ON publisher_queue(file_hash)"
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_pub_uploaded_hash ON publisher_uploaded(file_hash)"
        )

        self.conn.commit()

    def is_file_queued(self, file_hash: str) -> bool:
        """Check if a file is already in the queue (any status)."""
        c = self.conn.cursor()
        c.execute(
            "SELECT 1 FROM publisher_queue WHERE file_hash = ?", (file_hash,)
        )
        return c.fetchone() is not None

    def register_upload(
        self, filename: str, file_hash: str, caption: str = "", tags: str = ""
    ) -> bool:
        """Register a file for upload."""
        c = self.conn.cursor()
        try:
            c.execute(
                """
                INSERT INTO publisher_queue (filename, file_hash, caption, tags, status)
                VALUES (?, ?, ?, ?, 'queued')
                """,
                (filename, file_hash, caption, tags),
            )
            self.conn.commit()
            return True
        except Exception:
            return False

    def mark_uploaded(self, filename: str, post_url: str = ""):
        """Mark a file as successfully uploaded."""
        c = self.conn.cursor()
        c.execute(
            """
            UPDATE publisher_queue
            SET status = 'uploaded', uploaded_at = CURRENT_TIMESTAMP
            WHERE filename = ?
            """,
            (filename,),
        )
        c.execute(
            """
            INSERT OR REPLACE INTO publisher_uploaded
            (filename, file_hash, uploaded_at, post_url)
            SELECT filename, file_hash, uploaded_at, ?
            FROM publisher_queue WHERE filename = ?
            """,
            (post_url, filename),
        )
        self.conn.commit()

    def get_queued_files(self) -> list:
        """Get all queued files waiting for upload."""
        c = self.conn.cursor()
        c.execute(
            """
            SELECT id, filename, caption, tags
            FROM publisher_queue
            WHERE status = 'queued'
            ORDER BY queued_at
            """
        )
        return c.fetchall()

    def get_upload_status(self) -> dict:
        """Get counts of queued, uploaded, and skipped files."""
        c = self.conn.cursor()
        c.execute(
            "SELECT COUNT(*) FROM publisher_queue WHERE status = 'queued'"
        )
        queued = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM publisher_uploaded")
        uploaded = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM publisher_skipped")
        skipped = c.fetchone()[0]
        return {"queued": queued, "uploaded": uploaded, "skipped": skipped}

    def clear_queue(self):
        """Clear all queued files (but not uploaded/skipped)."""
        c = self.conn.cursor()
        c.execute("DELETE FROM publisher_queue WHERE status = 'queued'")
        self.conn.commit()