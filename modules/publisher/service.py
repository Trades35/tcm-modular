"""
Publisher service — Tumblr API client for posting NPF content.

Handles:
  - Blog discovery (get_user_blogs)
  - Quota tracking (daily Gemini limits for AI captions)
  - Posting NPF payloads with multipart media attachments
  - Proper error parsing (so users see "Invalid state" not "HTTP 400")
  - Retry with backoff on 429/5xx

No PySide6 dependency — this is pure logic, tested with mocks.
"""

import json
import logging
import mimetypes
import time
from pathlib import Path
from typing import Any, Optional

import requests
from requests_oauthlib import OAuth1Session

from core.config import get_config
from core.runtime import dev_mode_enabled

logger = logging.getLogger(__name__)

API_BASE = "https://api.tumblr.com/v2"


class PublisherService:
    """Uploads NPF posts to a Tumblr blog. Handles retries + error parsing."""

    DAILY_QUOTA_LIMIT = 20

    def __init__(self, blog_name: str) -> None:
        self.blog_name = blog_name
        self.cfg = get_config()
        self._oauth: Optional[OAuth1Session] = None
        self._init_oauth()

    def _init_oauth(self) -> None:
        if not self.cfg.has_tumblr_keys:
            logger.warning("Tumblr API keys not configured.")
            return
        try:
            self._oauth = OAuth1Session(
                self.cfg.get("tumblr_consumer_key"),
                client_secret=self.cfg.get("tumblr_consumer_secret"),
                resource_owner_key=self.cfg.get("tumblr_oauth_token"),
                resource_owner_secret=self.cfg.get("tumblr_oauth_secret"),
            )
        except Exception as exc:
            logger.error("Failed to init OAuth session: %s", exc)
            self._oauth = None

    @property
    def is_ready(self) -> bool:
        return self._oauth is not None

    def _clean_blog_name(self) -> str:
        name = self.blog_name
        name = name.replace("https://", "").replace("http://", "")
        name = name.replace(".tumblr.com", "")
        return name.strip("/")

    # ── Blog Discovery ───────────────────────────────────────────

    def get_user_blogs(self) -> list[dict]:
        """Fetch the list of blogs the authenticated user can post to."""
        if not self.is_ready:
            return []
        try:
            resp = self._oauth.get(f"{API_BASE}/user/info", timeout=30)
            resp.raise_for_status()
            user = resp.json().get("response", {}).get("user", {})
            blogs = []
            primary_name = user.get("name", "")
            if primary_name:
                blogs.append({
                    "name": primary_name,
                    "title": user.get("title", primary_name),
                    "primary": True,
                })
            for blog in user.get("blogs", []):
                name = blog.get("name", "")
                if name and name != primary_name:
                    blogs.append({
                        "name": name,
                        "title": blog.get("title", name),
                        "primary": False,
                    })
            return blogs
        except Exception as exc:
            logger.error("Failed to fetch user blogs: %s", exc)
            return []

    # ── NPF Posting ──────────────────────────────────────────────

    def post_npf(self, payload: dict[str, Any], media_files: dict[str, Path] | None = None) -> tuple[bool, str]:
        """
        Send an NPF payload to Tumblr.
        If media_files is provided, sends as multipart/form-data.
        Returns (success, error_message).
        """
        if dev_mode_enabled():
            return False, "Developer mode blocks live Tumblr posts. Restart without --dev to publish."
        if not self.is_ready:
            return False, "Tumblr API keys not configured."

        blog = self._clean_blog_name()
        url = f"{API_BASE}/blog/{blog}/posts"

        opened_files = []
        try:
            if media_files:
                # Multipart request (mixed text + local file attachments)
                data = {"json": json.dumps(payload)}
                files = {}
                for identifier, filepath in media_files.items():
                    fp = Path(filepath)
                    if not fp.is_file():
                        return False, f"Local media file missing: {fp.name}"
                    
                    fh = open(fp, "rb")
                    opened_files.append(fh)
                    mime_type = mimetypes.guess_type(fp.name)[0] or "application/octet-stream"
                    files[identifier] = (fp.name, fh, mime_type)

                resp = self._post_with_retry(url, data=data, files=files)
            else:
                # Pure text request (JSON)
                resp = self._post_with_retry(url, json=payload)

            if resp.status_code in (200, 201):
                return True, ""

            # Parse Tumblr's specific error structure if available
            error_msg = self._parse_error_response(resp)
            return False, error_msg

        except Exception as exc:
            logger.exception("NPF post failed")
            return False, str(exc)
        finally:
            for fh in opened_files:
                fh.close()

    def _post_with_retry(self, url: str, max_attempts: int = 3, **kwargs) -> requests.Response:
        """Retry on 429 and 5xx. Never retry on 4xx (except 429)."""
        last_resp = None
        for attempt in range(max_attempts):
            try:
                resp = self._oauth.post(url, timeout=120, **kwargs)
                last_resp = resp
                
                if resp.status_code in (200, 201):
                    return resp
                if resp.status_code == 429:
                    wait = 30 * (attempt + 1) # Respect rate limits
                    logger.warning("Rate limited (429). Waiting %d seconds...", wait)
                    time.sleep(wait)
                    continue
                if 500 <= resp.status_code < 600:
                    wait = 2 ** attempt
                    logger.warning("Server error (%d). Waiting %d seconds...", resp.status_code, wait)
                    time.sleep(wait)
                    continue
                    
                # 4xx error — don't retry
                return resp
            except requests.RequestException as exc:
                logger.warning("Request error: %s", exc)
                time.sleep(2 ** attempt)
        
        if last_resp is not None:
            return last_resp
        raise requests.RequestException("All retry attempts failed")

    @staticmethod
    def _parse_error_response(resp: requests.Response) -> str:
        """Extract a human-readable error from Tumblr's API response."""
        try:
            data = resp.json()
            # Tumblr usually returns: {"meta": {"status": 400, "msg": "..."}, "response": [...]}
            # Or for NPF specific errors: {"meta": {"status": 400, "msg": "Bad Request"}, "errors": [{"code": 8001, "title": "..."}]}
            
            meta_msg = data.get("meta", {}).get("msg", "")
            errors = data.get("errors", [])
            
            if errors:
                # Map known NPF error codes
                code = errors[0].get("code")
                title = errors[0].get("title", "")
                detail = errors[0].get("detail", "")
                
                known_errors = {
                    8001: "Invalid content structure (Tumblr rejected the layout or blocks).",
                    8002: "Rate limited by Tumblr.",
                    8003: "Invalid state (this blog cannot publish in this state).",
                    8004: "Too many tags (maximum 30).",
                    8005: "Post exceeds Tumblr's size limit."
                }
                
                if code in known_errors:
                    return f"{known_errors[code]} ({title} - {detail})".strip()
                return f"Tumblr API Error {code}: {title} - {detail}".strip()
                
            if meta_msg and meta_msg != "Bad Request":
                return meta_msg
                
            return f"HTTP {resp.status_code}: {resp.text[:150]}"
        except ValueError:
            return f"HTTP {resp.status_code}: {resp.text[:150]}"
