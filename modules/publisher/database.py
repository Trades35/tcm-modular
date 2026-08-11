"""
Publisher database — tracks queued, uploaded, and skipped files.
Self-contained, no core file dependencies.
"""

import sqlite3
import os
from pathlib import Path
from typing import Optional, List, Dict, Tuple


class PublisherDatabase:
    """SQLite database for publisher queue management."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._conn = None

    @property
    def conn(self):
        if self._conn is None:
            self._conn = sqlite3.connect(str(self.db_path))
            self._conn.row_factory = sqlite3.Row
        return self._conn

    def init_tables(self):
        """Create publisher tables if they don't exist."""
        cursor = self.conn.cursor()
        
        # Check if old table exists with old schema
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='publisher_queue'")
        table_exists = cursor.fetchone() is not None
        
        if table_exists:
            # Check if we need to migrate from old schema (filename) to new schema (file_path)
            cursor.execute("PRAGMA table_info(publisher_queue)")
            columns = [col[1] for col in cursor.fetchall()]
            
            if "file_path" not in columns and "filename" in columns:
                # Old schema — rename table and recreate
                cursor.execute("ALTER TABLE publisher_queue RENAME TO publisher_queue_old")
                self.conn.commit()
                
                # Create new table with file_path and mature_label
                cursor.execute("""
                    CREATE TABLE publisher_queue (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        file_path TEXT UNIQUE NOT NULL,
                        file_hash TEXT NOT NULL,
                        caption TEXT DEFAULT '',
                        tags TEXT DEFAULT '',
                        mature_label TEXT DEFAULT 'safe',
                        status TEXT DEFAULT 'queued',
                        uploaded_at TIMESTAMP,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                
                # Migrate data from old table
                cursor.execute("""
                    INSERT INTO publisher_queue (file_path, file_hash, caption, tags, status, uploaded_at, created_at)
                    SELECT filename, file_hash, caption, tags, status, uploaded_at, created_at
                    FROM publisher_queue_old
                """)
                self.conn.commit()
                
                # Drop old table
                cursor.execute("DROP TABLE publisher_queue_old")
                self.conn.commit()
        else:
            # Fresh table with mature_label
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS publisher_queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT UNIQUE NOT NULL,
                    file_hash TEXT NOT NULL,
                    caption TEXT DEFAULT '',
                    tags TEXT DEFAULT '',
                    mature_label TEXT DEFAULT 'safe',
                    status TEXT DEFAULT 'queued',
                    uploaded_at TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
        
        # Migration: Add mature_label if missing (for existing databases)
        cursor.execute("PRAGMA table_info(publisher_queue)")
        columns = [col[1] for col in cursor.fetchall()]
        if "mature_label" not in columns:
            cursor.execute("ALTER TABLE publisher_queue ADD COLUMN mature_label TEXT DEFAULT 'safe'")
            self.conn.commit()
        
        # Folder tags table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS publisher_folder_tags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                folder_name TEXT UNIQUE NOT NULL,
                tags TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # Settings table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS publisher_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        
        # ── Quota tracking table ──────────────────────────────
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS quota_tracking (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                date TEXT NOT NULL,
                count INTEGER DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_publisher_queue_hash ON publisher_queue(file_hash)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_publisher_queue_status ON publisher_queue(status)")
        
        self.conn.commit()
        self._ensure_default_folder_tags()
        self._ensure_default_settings()
        self._ensure_quota_record()

    def _ensure_default_folder_tags(self):
        cursor = self.conn.cursor()
        cursor.execute(
            "INSERT OR IGNORE INTO publisher_folder_tags (folder_name, tags) VALUES (?, ?)",
            ("_general", "")
        )
        self.conn.commit()

    def _ensure_default_settings(self):
        """Ensure default settings exist."""
        cursor = self.conn.cursor()
        defaults = [
            ("auto_detect_folders", "true"),
            ("auto_apply_tags", "true"),
        ]
        for key, value in defaults:
            cursor.execute(
                "INSERT OR IGNORE INTO publisher_settings (key, value) VALUES (?, ?)",
                (key, value)
            )
        self.conn.commit()

    def _ensure_quota_record(self):
        """Ensure a quota record exists for today."""
        from datetime import datetime
        import pytz
        
        pacific = pytz.timezone("America/Los_Angeles")
        today = datetime.now(pacific).strftime("%Y-%m-%d")
        
        cursor = self.conn.cursor()
        cursor.execute(
            "INSERT OR IGNORE INTO quota_tracking (id, date, count) VALUES (1, ?, 0)",
            (today,)
        )
        self.conn.commit()

    # ═══════════════════════════════════════════════════════════════
    # SETTINGS
    # ═══════════════════════════════════════════════════════════════

    def get_setting(self, key: str, default: str = "true") -> str:
        cursor = self.conn.cursor()
        cursor.execute("SELECT value FROM publisher_settings WHERE key = ?", (key,))
        row = cursor.fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str):
        cursor = self.conn.cursor()
        cursor.execute("""
            INSERT OR REPLACE INTO publisher_settings (key, value)
            VALUES (?, ?)
        """, (key, value))
        self.conn.commit()

    # ═══════════════════════════════════════════════════════════════
    # QUOTA TRACKING
    # ═══════════════════════════════════════════════════════════════

    def get_quota(self) -> Tuple[str, int]:
        """
        Get the current quota date and count.
        Returns (date, count) or (None, 0) if no record exists.
        """
        from datetime import datetime
        import pytz
        
        cursor = self.conn.cursor()
        cursor.execute("SELECT date, count FROM quota_tracking WHERE id = 1")
        row = cursor.fetchone()
        
        if row is None:
            # Create a new record for today
            pacific = pytz.timezone("America/Los_Angeles")
            today = datetime.now(pacific).strftime("%Y-%m-%d")
            cursor.execute(
                "INSERT INTO quota_tracking (id, date, count) VALUES (1, ?, 0)",
                (today,)
            )
            self.conn.commit()
            return today, 0
        
        return row[0], row[1]

    def increment_quota(self) -> int:
        """
        Increment the quota count by 1.
        Returns the new count.
        """
        from datetime import datetime
        import pytz
        
        pacific = pytz.timezone("America/Los_Angeles")
        today = datetime.now(pacific).strftime("%Y-%m-%d")
        
        cursor = self.conn.cursor()
        
        # Check if the date has changed (new day)
        cursor.execute("SELECT date, count FROM quota_tracking WHERE id = 1")
        row = cursor.fetchone()
        
        if row is None or row[0] != today:
            # New day — reset count to 1
            cursor.execute("""
                INSERT OR REPLACE INTO quota_tracking (id, date, count, updated_at)
                VALUES (1, ?, 1, CURRENT_TIMESTAMP)
            """, (today,))
            new_count = 1
        else:
            # Same day — increment
            new_count = row[1] + 1
            cursor.execute("""
                UPDATE quota_tracking
                SET count = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = 1
            """, (new_count,))
        
        self.conn.commit()
        return new_count

    def reset_quota(self) -> None:
        """Reset quota count to 0 for today."""
        from datetime import datetime
        import pytz
        
        pacific = pytz.timezone("America/Los_Angeles")
        today = datetime.now(pacific).strftime("%Y-%m-%d")
        
        cursor = self.conn.cursor()
        cursor.execute("""
            INSERT OR REPLACE INTO quota_tracking (id, date, count, updated_at)
            VALUES (1, ?, 0, CURRENT_TIMESTAMP)
        """, (today,))
        self.conn.commit()

    # ═══════════════════════════════════════════════════════════════
    # QUEUE OPERATIONS
    # ═══════════════════════════════════════════════════════════════

    def register_upload(self, file_path: str, file_hash: str, caption: str = "", tags: str = "", mature_label: str = "safe") -> bool:
        cursor = self.conn.cursor()
        try:
            cursor.execute("""
                INSERT OR IGNORE INTO publisher_queue (file_path, file_hash, caption, tags, mature_label, status)
                VALUES (?, ?, ?, ?, ?, 'queued')
            """, (file_path, file_hash, caption, tags, mature_label))
            self.conn.commit()
            return cursor.rowcount > 0
        except sqlite3.IntegrityError:
            return False

    def get_queued_files(self) -> List[tuple]:
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT id, file_path, caption, tags, mature_label, file_hash
            FROM publisher_queue
            WHERE status = 'queued'
            ORDER BY created_at
        """)
        return cursor.fetchall()

    def get_uploaded_files(self) -> List[tuple]:
        """Get all uploaded files with their captions."""
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT id, file_path, caption, tags, uploaded_at
            FROM publisher_queue
            WHERE status = 'uploaded'
            ORDER BY uploaded_at DESC
        """)
        return cursor.fetchall()

    def mark_uploaded(self, file_path: str) -> bool:
        cursor = self.conn.cursor()
        cursor.execute("""
            UPDATE publisher_queue
            SET status = 'uploaded', uploaded_at = CURRENT_TIMESTAMP
            WHERE file_path = ?
        """, (file_path,))
        self.conn.commit()
        return cursor.rowcount > 0

    def mark_skipped(self, file_path: str) -> bool:
        cursor = self.conn.cursor()
        cursor.execute("""
            UPDATE publisher_queue
            SET status = 'skipped'
            WHERE file_path = ?
        """, (file_path,))
        self.conn.commit()
        return cursor.rowcount > 0

    def clear_queue(self):
        cursor = self.conn.cursor()
        cursor.execute("DELETE FROM publisher_queue WHERE status = 'queued'")
        self.conn.commit()

    def is_file_queued(self, file_hash: str) -> bool:
        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT id FROM publisher_queue WHERE file_hash = ? AND status IN ('queued', 'uploaded')",
            (file_hash,)
        )
        return cursor.fetchone() is not None

    def get_upload_status(self) -> dict:
        cursor = self.conn.cursor()
        cursor.execute("SELECT status, COUNT(*) FROM publisher_queue GROUP BY status")
        rows = cursor.fetchall()
        status = {"queued": 0, "uploaded": 0, "skipped": 0}
        for row in rows:
            status[row[0]] = row[1]
        return status

    # ═══════════════════════════════════════════════════════════════
    # CAPTION UPDATE
    # ═══════════════════════════════════════════════════════════════

    def update_caption(self, file_path: str, caption: str):
        """Update the caption for an uploaded file."""
        cursor = self.conn.cursor()
        cursor.execute("""
            UPDATE publisher_queue
            SET caption = ?
            WHERE file_path = ?
        """, (caption, file_path))
        self.conn.commit()

    # ═══════════════════════════════════════════════════════════════
    # MIGRATION — Fix stale entries (filename-only → full path)
    # ═══════════════════════════════════════════════════════════════

    def migrate_filename_to_path(self, queue_dir: Path) -> int:
        """
        Migrate old entries that have just a filename (no subfolder) to full relative paths.
        Returns number of entries migrated.
        """
        cursor = self.conn.cursor()
        cursor.execute("SELECT id, file_path FROM publisher_queue WHERE status = 'queued'")
        rows = cursor.fetchall()
        count = 0

        for row in rows:
            row_id = row[0]
            current_path = row[1]

            # Check if this is just a filename (no path separator)
            if "/" not in current_path and "\\" not in current_path:
                # Search for the file in the queue directory (including subfolders)
                found_path = None
                for root, dirs, files in os.walk(queue_dir):
                    if current_path in files:
                        rel_path = str(Path(root).relative_to(queue_dir))
                        if rel_path == ".":
                            rel_path = current_path
                        else:
                            rel_path = str(Path(rel_path) / current_path)
                        found_path = rel_path
                        break

                if found_path:
                    cursor.execute("""
                        UPDATE publisher_queue
                        SET file_path = ?
                        WHERE id = ?
                    """, (found_path, row_id))
                    count += 1

        self.conn.commit()
        return count

    # ═══════════════════════════════════════════════════════════════
    # FOLDER TAGS
    # ═══════════════════════════════════════════════════════════════

    def set_folder_tags(self, folder_name_or_dict, tags: str = None) -> None:
        """
        Set folder tag mappings.
        Can be called with:
          - A dict: set_folder_tags({"cars": "cars, luxury"})
          - Two strings: set_folder_tags("cars", "cars, luxury")
        """
        cursor = self.conn.cursor()
        
        # If called with a dict
        if isinstance(folder_name_or_dict, dict):
            for folder_name, tag_str in folder_name_or_dict.items():
                cursor.execute("""
                    INSERT INTO publisher_folder_tags (folder_name, tags)
                    VALUES (?, ?)
                    ON CONFLICT(folder_name) DO UPDATE SET tags = excluded.tags
                """, (folder_name, tag_str))
        else:
            # Called with folder_name, tags
            cursor.execute("""
                INSERT INTO publisher_folder_tags (folder_name, tags)
                VALUES (?, ?)
                ON CONFLICT(folder_name) DO UPDATE SET tags = excluded.tags
            """, (folder_name_or_dict, tags))
        
        self.conn.commit()

    def get_folder_tags(self) -> Dict[str, str]:
        """Get all folder tag mappings."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT folder_name, tags FROM publisher_folder_tags")
        return {row[0]: row[1] for row in cursor.fetchall()}

    def get_folder_tag(self, folder_name: str) -> Optional[str]:
        """Get tags for a specific folder."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT tags FROM publisher_folder_tags WHERE folder_name = ?", (folder_name,))
        row = cursor.fetchone()
        return row["tags"] if row else None

    def delete_folder_tags(self, folder_name: str):
        """Delete a folder tag mapping."""
        cursor = self.conn.cursor()
        cursor.execute("DELETE FROM publisher_folder_tags WHERE folder_name = ?", (folder_name,))
        self.conn.commit()

    def close(self):
        if self._conn:
            self._conn.close()
            self._conn = None