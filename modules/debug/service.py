"""
Debug service — monitors downloads for anomalies.
Singleton pattern — shared instance between worker and UI.
No Qt dependency. Callback-based for real-time UI updates.
"""

import json
import logging
import re
import time
from typing import Optional

logger = logging.getLogger(__name__)


class DebugService:
    """Monitors Archiver activity and detects anomalies."""

    def __init__(self):
        from .database import DebugDatabase
        self.db = DebugDatabase()
        self._on_anomaly = None
        self._stats = {
            "batches_processed": 0,
            "posts_processed": 0,
            "double_videos": 0,
            "new_block_types": set(),
            "api_errors": 0,
            "http_429s": 0,
            "cdn_domains": set(),
        }

    def set_callback(self, callback):
        """Set callback for real-time anomaly alerts."""
        self._on_anomaly = callback

    def _alert(self, category: str, severity: str, message: str, details: str = None, post_id: str = None):
        """Log anomaly and notify callback."""
        self.db.log(category, severity, message, details, post_id)
        if self._on_anomaly:
            self._on_anomaly({
                "category": category,
                "severity": severity,
                "message": message,
                "details": details,
                "post_id": post_id,
            })

    # ═══════════════════════════════════════════════════════════════
    # MONITORS
    # ═══════════════════════════════════════════════════════════════

    def monitor_batch(self, batch_num: int, photos: int, videos: int, text: int):
        """Check batch composition for anomalies."""
        self._stats["batches_processed"] += 1

    def monitor_post(self, post: dict, post_id: str, image_count: int, video_count: int):
        """Check individual post for anomalies."""
        self._stats["posts_processed"] += 1

        # Check for double video downloads (possible transcoder artifact)
        if video_count > 1:
            self._stats["double_videos"] += 1
            self._alert(
                "video_integrity",
                "WARNING",
                f"Post {post_id}: {video_count} video URLs found — possible transcoder artifact",
                f"Multiple video versions detected. Check for audio differences between files.",
                post_id,
            )

        # Check for new NPF block types
        content = post.get("content", [])
        for block in content:
            btype = block.get("type", "")
            if btype and btype not in ("text", "image", "video", "audio", "link"):
                if btype not in self._stats["new_block_types"]:
                    self._stats["new_block_types"].add(btype)
                    self._alert(
                        "npf_structure",
                        "WARNING",
                        f"New NPF block type detected: '{btype}'",
                        f"Post {post_id} contains an unrecognized content block type. Extraction may need updating.",
                        post_id,
                    )

        # Track CDN domains
        for field in ["body", "caption"]:
            content = post.get(field, "")
            if isinstance(content, str):
                for domain in re.findall(r'https?://([^/]+\.media\.tumblr\.com)', content):
                    self._stats["cdn_domains"].add(domain)

    def monitor_api_response(self, status_code: int, url: str = ""):
        """Track API response anomalies."""
        if status_code == 429:
            self._stats["http_429s"] += 1
            self._alert(
                "api_rate_limit",
                "WARNING",
                f"HTTP 429 rate limit hit",
                f"URL: {url}. Backoff triggered.",
            )
        elif status_code >= 500:
            self._stats["api_errors"] += 1
            self._alert(
                "api_error",
                "ERROR",
                f"HTTP {status_code} server error",
                f"URL: {url}",
            )

    def monitor_video_integrity(self, post_id: str, cdn_url: str, file_size: int, has_audio: bool):
        """Check video file for audio track presence."""
        if not has_audio:
            self._alert(
                "video_integrity",
                "ERROR",
                f"Post {post_id}: Video file has no audio track",
                f"CDN URL: {cdn_url}. File size: {file_size/1024/1024:.1f} MB. Tumblr's transcoder may have stripped audio.",
                post_id,
            )

    def get_stats(self) -> dict:
        """Get current monitoring statistics."""
        s = self._stats
        db_s = self.db.get_stats()
        return {
            "batches": s["batches_processed"],
            "posts": s["posts_processed"],
            "double_videos": s["double_videos"],
            "new_block_types": list(s["new_block_types"]),
            "api_errors": s["api_errors"],
            "http_429s": s["http_429s"],
            "cdn_domains": list(s["cdn_domains"]),
            "db_total": db_s["total"],
            "db_errors": db_s["errors"],
            "db_warnings": db_s["warnings"],
            "db_categories": db_s["categories"],
        }

    def get_recent_anomalies(self, limit: int = 50) -> list:
        """Get recent anomalies from database."""
        return self.db.get_recent(limit)

    def clear_history(self):
        """Clear all anomaly history."""
        self.db.clear()
        self._stats = {
            "batches_processed": 0,
            "posts_processed": 0,
            "double_videos": 0,
            "new_block_types": set(),
            "api_errors": 0,
            "http_429s": 0,
            "cdn_domains": set(),
        }

    def close(self):
        self.db.close()


# ── Singleton ────────────────────────────────────────────────────
_debug_instance: Optional[DebugService] = None


def get_debug_service() -> DebugService:
    """Get or create the singleton DebugService instance."""
    global _debug_instance
    if _debug_instance is None:
        _debug_instance = DebugService()
    return _debug_instance