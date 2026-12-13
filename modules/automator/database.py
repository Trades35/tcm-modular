"""
Automator database — queue staging and Gemini quota tracking.
"""

import json
import logging
import sqlite3
from datetime import date
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class AutomatorDatabase:
    """Manages the file upload queue and daily Gemini quota."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._conn: Optional[sqlite3.Connection] = None
        self._init_tables()

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _init_tables(self) -> None:
        c = self.conn.cursor()
        c.execute("""
            CREATE TABLE IF NOT EXISTS queue_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filepath TEXT NOT NULL UNIQUE,
                filename TEXT NOT NULL,
                status TEXT DEFAULT 'pending',
                folder_tag TEXT DEFAULT '',
                uploaded_dir TEXT DEFAULT '',
                caption TEXT DEFAULT '',
                error_msg TEXT DEFAULT '',
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS quota_tracker (
                date TEXT PRIMARY KEY,
                used INTEGER DEFAULT 0,
                limit_val INTEGER DEFAULT 20
            )
        """)
        columns = {row[1] for row in c.execute("PRAGMA table_info(queue_files)")}
        if "uploaded_dir" not in columns:
            c.execute("ALTER TABLE queue_files ADD COLUMN uploaded_dir TEXT DEFAULT ''")
        self.conn.commit()

    # ── Quota Tracking ───────────────────────────────────────────

    def _today(self) -> str:
        return date.today().isoformat()

    def get_quota_status(self) -> dict:
        """Returns {used, limit, remaining, reset_date}."""
        today = self._today()
        c = self.conn.cursor()
        c.execute("SELECT used, limit_val FROM quota_tracker WHERE date = ?", (today,))
        row = c.fetchone()
        if row:
            used, limit = row["used"], row["limit_val"]
        else:
            used, limit = 0, 20
            c.execute("INSERT INTO quota_tracker (date, used, limit_val) VALUES (?, ?, ?)", (today, used, limit))
            self.conn.commit()
        return {
            "used": used,
            "limit": limit,
            "remaining": max(0, limit - used),
            "reset_date": today,
        }

    def increment_quota(self) -> None:
        """Call once per successful Gemini request."""
        today = self._today()
        c = self.conn.cursor()
        c.execute("INSERT OR IGNORE INTO quota_tracker (date, used, limit_val) VALUES (?, 0, 20)", (today,))
        c.execute("UPDATE quota_tracker SET used = used + 1 WHERE date = ?", (today,))
        self.conn.commit()

    # ── Queue Management ────────────────────────────────────────

    def add_file(self, filepath: str, folder_tag: str = "") -> int:
        c = self.conn.cursor()
        filename = Path(filepath).name
        c.execute("""
            INSERT OR IGNORE INTO queue_files (filepath, filename, folder_tag)
            VALUES (?, ?, ?)
        """, (filepath, filename, folder_tag))
        inserted = c.rowcount == 1
        file_id = c.lastrowid if inserted else 0
        self.conn.commit()
        return file_id or 0

    def add_files(self, files: list[tuple[str, str]]) -> int:
        """Add many files in one transaction; return the number of new entries."""
        if not files:
            return 0
        values = [
            (path, Path(path).name, tag, uploaded_dir)
            for item in files
            for path, tag, uploaded_dir in [(*item, "")[:3]]
        ]
        before = self.conn.total_changes
        self.conn.executemany(
            "INSERT OR IGNORE INTO queue_files (filepath, filename, folder_tag, uploaded_dir) VALUES (?, ?, ?, ?)",
            values,
        )
        added = self.conn.total_changes - before
        self.conn.commit()
        return added

    def update_metadata(self, file_id: int, caption: str, folder_tag: str) -> bool:
        c = self.conn.cursor()
        c.execute(
            "UPDATE queue_files SET caption = ?, folder_tag = ? WHERE id = ?",
            (caption, folder_tag, file_id),
        )
        self.conn.commit()
        return c.rowcount > 0

    def get_pending_files(self) -> list[dict]:
        c = self.conn.cursor()
        c.execute("SELECT * FROM queue_files WHERE status = 'pending' ORDER BY added_at ASC")
        return [dict(row) for row in c.fetchall()]

    def get_all_files(self) -> list[dict]:
        """Return the complete queue history, with pending items first."""
        c = self.conn.cursor()
        c.execute("""
            SELECT * FROM queue_files
            ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'failed' THEN 1 ELSE 2 END,
                     added_at ASC
        """)
        return [dict(row) for row in c.fetchall()]

    def get_queue_status(self) -> dict[str, int]:
        c = self.conn.cursor()
        c.execute("SELECT status, COUNT(*) AS count FROM queue_files GROUP BY status")
        status = {"pending": 0, "uploaded": 0, "failed": 0}
        for row in c.fetchall():
            status[row["status"]] = row["count"]
        return status

    def remove_file(self, file_id: int) -> bool:
        c = self.conn.cursor()
        c.execute("DELETE FROM queue_files WHERE id = ?", (file_id,))
        self.conn.commit()
        return c.rowcount > 0

    def retry_file(self, file_id: int) -> bool:
        c = self.conn.cursor()
        c.execute(
            "UPDATE queue_files SET status = 'pending', error_msg = '' WHERE id = ? AND status = 'failed'",
            (file_id,),
        )
        self.conn.commit()
        return c.rowcount > 0

    def update_file(self, file_id: int, status: str, caption: str = "", error_msg: str = "") -> None:
        c = self.conn.cursor()
        c.execute("""
            UPDATE queue_files
            SET status = ?, caption = ?, error_msg = ?
            WHERE id = ?
        """, (status, caption, error_msg, file_id))
        self.conn.commit()

    def mark_uploaded(self, file_id: int, caption: str, filepath: str, move_error: str = "") -> None:
        """Record Tumblr success and the file's current location."""
        c = self.conn.cursor()
        c.execute(
            "UPDATE queue_files SET status = 'uploaded', caption = ?, filepath = ?, filename = ?, error_msg = ? WHERE id = ?",
            (caption, filepath, Path(filepath).name, move_error, file_id),
        )
        self.conn.commit()

    def clear_queue(self) -> None:
        c = self.conn.cursor()
        c.execute("DELETE FROM queue_files")
        self.conn.commit()
