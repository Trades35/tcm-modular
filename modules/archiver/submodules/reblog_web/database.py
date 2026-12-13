"""
Local SQLite cache for a post's notes.

Tumblr's notes endpoint is paginated and has no "reblogs only" mode,
so for popular posts (tens of thousands of notes) a full fetch is many
requests. This cache makes it tractable: every page is written to disk
immediately, so a download can be stopped and resumed across runs and
across app restarts.

Notes DB lives in the app data dir (persistent), not in the OS temp
dir — the whole point is that it survives reboots.
"""

import json
import sqlite3
from pathlib import Path
from typing import Optional


class NotesDatabase:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._create_tables()

    def _create_tables(self):
        c = self.conn.cursor()
        c.execute("""
            CREATE TABLE IF NOT EXISTS notes (
                post_id TEXT NOT NULL,
                blog_name TEXT,
                note_type TEXT,
                timestamp INTEGER,
                reblog_parent_blog_name TEXT,
                added_text TEXT,
                raw_json TEXT,
                UNIQUE(post_id, blog_name, timestamp, note_type)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS fetch_progress (
                post_id TEXT PRIMARY KEY,
                before_timestamp INTEGER,
                total_notes_reported INTEGER,
                notes_fetched INTEGER,
                is_complete INTEGER DEFAULT 0
            )
        """)
        c.execute("CREATE INDEX IF NOT EXISTS idx_notes_post_type ON notes(post_id, note_type)")
        self.conn.commit()

    def save_notes_batch(self, post_id: str, notes: list):
        """INSERT OR IGNORE — re-fetching overlapping pages never dupes."""
        c = self.conn.cursor()
        for note in notes:
            c.execute(
                """INSERT OR IGNORE INTO notes
                   (post_id, blog_name, note_type, timestamp, reblog_parent_blog_name, added_text, raw_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    post_id,
                    note.get("blog_name"),
                    note.get("type"),
                    note.get("timestamp"),
                    note.get("reblog_parent_blog_name"),
                    note.get("added_text"),
                    json.dumps(note),
                ),
            )
        self.conn.commit()

    def get_reblog_notes(self, post_id: str) -> list:
        c = self.conn.cursor()
        c.execute(
            "SELECT raw_json FROM notes WHERE post_id = ? AND note_type = 'reblog' "
            "ORDER BY timestamp ASC",
            (post_id,),
        )
        return [json.loads(row[0]) for row in c.fetchall()]

    def get_notes_count(self, post_id: str) -> int:
        c = self.conn.cursor()
        c.execute("SELECT COUNT(*) FROM notes WHERE post_id = ?", (post_id,))
        return c.fetchone()[0]

    def get_progress(self, post_id: str) -> Optional[dict]:
        c = self.conn.cursor()
        c.execute(
            "SELECT before_timestamp, total_notes_reported, notes_fetched, is_complete "
            "FROM fetch_progress WHERE post_id = ?",
            (post_id,),
        )
        row = c.fetchone()
        if not row:
            return None
        return {
            "before_timestamp": row[0],
            "total_notes_reported": row[1],
            "notes_fetched": row[2],
            "is_complete": bool(row[3]),
        }

    def save_progress(
        self,
        post_id: str,
        before_timestamp,
        total_notes_reported: int,
        notes_fetched: int,
        is_complete: bool,
    ):
        c = self.conn.cursor()
        c.execute(
            """INSERT INTO fetch_progress
                   (post_id, before_timestamp, total_notes_reported, notes_fetched, is_complete)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(post_id) DO UPDATE SET
                   before_timestamp=excluded.before_timestamp,
                   total_notes_reported=excluded.total_notes_reported,
                   notes_fetched=excluded.notes_fetched,
                   is_complete=excluded.is_complete""",
            (post_id, before_timestamp, total_notes_reported, notes_fetched, int(is_complete)),
        )
        self.conn.commit()

    def reset_progress(self, post_id: str):
        c = self.conn.cursor()
        c.execute("DELETE FROM notes WHERE post_id = ?", (post_id,))
        c.execute("DELETE FROM fetch_progress WHERE post_id = ?", (post_id,))
        self.conn.commit()

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass