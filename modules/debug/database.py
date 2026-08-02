"""
Debug database — stores anomaly history for trend analysis.
"""

import sqlite3
from pathlib import Path
from typing import Optional


DB_PATH = Path.home() / ".tcm-debug" / "debug.db"


class DebugDatabase:
    """Stores debug anomalies for historical tracking."""

    def __init__(self):
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._init_tables()

    def _init_tables(self):
        c = self.conn.cursor()
        c.execute("""
            CREATE TABLE IF NOT EXISTS anomalies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL,
                severity TEXT NOT NULL,
                message TEXT NOT NULL,
                details TEXT,
                post_id TEXT,
                detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        c.execute("CREATE INDEX IF NOT EXISTS idx_anomaly_cat ON anomalies(category)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_anomaly_time ON anomalies(detected_at)")
        self.conn.commit()

    def log(self, category: str, severity: str, message: str, details: str = None, post_id: str = None):
        c = self.conn.cursor()
        c.execute(
            "INSERT INTO anomalies (category, severity, message, details, post_id) VALUES (?,?,?,?,?)",
            (category, severity, message, details, post_id),
        )
        self.conn.commit()

    def get_recent(self, limit: int = 100) -> list:
        c = self.conn.cursor()
        c.execute("SELECT * FROM anomalies ORDER BY detected_at DESC LIMIT ?", (limit,))
        return c.fetchall()

    def get_by_category(self, category: str, limit: int = 50) -> list:
        c = self.conn.cursor()
        c.execute(
            "SELECT * FROM anomalies WHERE category = ? ORDER BY detected_at DESC LIMIT ?",
            (category, limit),
        )
        return c.fetchall()

    def get_stats(self) -> dict:
        c = self.conn.cursor()
        c.execute("SELECT COUNT(*) FROM anomalies")
        total = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM anomalies WHERE severity = 'ERROR'")
        errors = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM anomalies WHERE severity = 'WARNING'")
        warnings = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM anomalies WHERE severity = 'INFO'")
        info = c.fetchone()[0]
        c.execute("SELECT category, COUNT(*) as cnt FROM anomalies GROUP BY category ORDER BY cnt DESC")
        categories = {row["category"]: row["cnt"] for row in c.fetchall()}
        return {
            "total": total,
            "errors": errors,
            "warnings": warnings,
            "info": info,
            "categories": categories,
        }

    def clear(self):
        c = self.conn.cursor()
        c.execute("DELETE FROM anomalies")
        self.conn.commit()

    def close(self):
        self.conn.close()