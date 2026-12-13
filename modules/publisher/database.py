"""
Publisher database — drafts storage.

Composing a post takes effort (writing text, adding media, tags).
Losing that effort because Tumblr's API hiccuped is unacceptable.
This SQLite store persists drafts locally so they survive crashes,
restarts, and failed posts.

Only the drafts table lives here. The actual Tumblr post queue
(the files waiting to be uploaded) belongs to the Automator module.
"""

import json
import logging
import sqlite3
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class PublisherDatabase:
    """Manages local drafts for the Publisher module."""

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

    def __enter__(self) -> "PublisherDatabase":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _init_tables(self) -> None:
        c = self.conn.cursor()
        c.execute("""
            CREATE TABLE IF NOT EXISTS publisher_drafts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                blog_name TEXT NOT NULL,
                title TEXT DEFAULT '',
                body_blocks TEXT NOT NULL,
                tags TEXT DEFAULT '',
                state TEXT DEFAULT 'queue',
                mature_label TEXT DEFAULT 'safe',
                mature_sub_labels TEXT DEFAULT '',
                media_identifiers TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        self.conn.commit()

    # ── Draft CRUD ───────────────────────────────────────────────

    def create_draft(
        self,
        blog_name: str,
        title: str = "",
        body_blocks: list[dict] | None = None,
        tags: str = "",
        state: str = "queue",
        mature_label: str = "safe",
        mature_sub_labels: list[str] | None = None,
        media_identifiers: dict[str, str] | None = None,
    ) -> int:
        """
        Create a new draft. Returns the new draft's ID.
        Blocks and identifiers are stored as JSON — the DB doesn't care
        what's inside them.
        """
        c = self.conn.cursor()
        c.execute("""
            INSERT INTO publisher_drafts
            (blog_name, title, body_blocks, tags, state, mature_label,
             mature_sub_labels, media_identifiers)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            blog_name,
            title,
            json.dumps(body_blocks or []),
            tags,
            state,
            mature_label,
            ",".join(mature_sub_labels or []),
            json.dumps(media_identifiers or {}),
        ))
        self.conn.commit()
        last_id = c.lastrowid
        if last_id is None:
            raise RuntimeError("Insert failed — no rowid returned")
        return last_id

    def update_draft(
        self,
        draft_id: int,
        title: Optional[str] = None,
        body_blocks: Optional[list[dict]] = None,
        tags: Optional[str] = None,
        state: Optional[str] = None,
        mature_label: Optional[str] = None,
        mature_sub_labels: Optional[list[str]] = None,
        media_identifiers: Optional[dict[str, str]] = None,
        blog_name: Optional[str] = None,
    ) -> None:
        """Update any subset of draft fields. NULL means 'leave unchanged'."""
        fields = []
        values = []

        if blog_name is not None:
            fields.append("blog_name = ?")
            values.append(blog_name)
        if title is not None:
            fields.append("title = ?")
            values.append(title)
        if body_blocks is not None:
            fields.append("body_blocks = ?")
            values.append(json.dumps(body_blocks))
        if tags is not None:
            fields.append("tags = ?")
            values.append(tags)
        if state is not None:
            fields.append("state = ?")
            values.append(state)
        if mature_label is not None:
            fields.append("mature_label = ?")
            values.append(mature_label)
        if mature_sub_labels is not None:
            fields.append("mature_sub_labels = ?")
            values.append(",".join(mature_sub_labels))
        if media_identifiers is not None:
            fields.append("media_identifiers = ?")
            values.append(json.dumps(media_identifiers))

        if not fields:
            return

        fields.append("updated_at = CURRENT_TIMESTAMP")
        values.append(draft_id)

        c = self.conn.cursor()
        c.execute(
            f"UPDATE publisher_drafts SET {', '.join(fields)} WHERE id = ?",
            values,
        )
        self.conn.commit()

    def get_draft(self, draft_id: int) -> Optional[dict]:
        c = self.conn.cursor()
        c.execute("SELECT * FROM publisher_drafts WHERE id = ?", (draft_id,))
        row = c.fetchone()
        if not row:
            return None
        return self._row_to_dict(row)

    def list_drafts(self, blog_name: Optional[str] = None) -> list[dict]:
        """List drafts newest-first, optionally filtered by blog."""
        c = self.conn.cursor()
        if blog_name:
            c.execute(
                "SELECT * FROM publisher_drafts WHERE blog_name = ? "
                "ORDER BY updated_at DESC",
                (blog_name,),
            )
        else:
            c.execute("SELECT * FROM publisher_drafts ORDER BY updated_at DESC")
        return [self._row_to_dict(row) for row in c.fetchall()]

    def delete_draft(self, draft_id: int) -> bool:
        c = self.conn.cursor()
        c.execute("DELETE FROM publisher_drafts WHERE id = ?", (draft_id,))
        self.conn.commit()
        return c.rowcount > 0

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict:
        """Convert a raw row to a dict with JSON fields decoded."""
        d = dict(row)
        d["body_blocks"] = json.loads(d.get("body_blocks") or "[]")
        d["media_identifiers"] = json.loads(d.get("media_identifiers") or "{}")
        d["mature_sub_labels"] = [
            s for s in (d.get("mature_sub_labels") or "").split(",") if s
        ]
        return d