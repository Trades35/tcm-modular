"""
Automator service — uploads files to Tumblr with optional AI captions.
"""

import logging
from pathlib import Path
from typing import Optional, Tuple

from core.config import get_config
from core.runtime import dev_mode_enabled

logger = logging.getLogger(__name__)


class AutomatorService:
    """Handles bulk uploads from the queue."""

    def __init__(self, blog_name: str) -> None:
        self.blog_name = blog_name
        cfg = get_config()
        self._consumer_key = cfg.get("tumblr_consumer_key")
        self._consumer_secret = cfg.get("tumblr_consumer_secret")
        self._oauth_token = cfg.get("tumblr_oauth_token")
        self._oauth_secret = cfg.get("tumblr_oauth_secret")

        import pytumblr
        self.client = pytumblr.TumblrRestClient(
            self._consumer_key, self._consumer_secret,
            self._oauth_token, self._oauth_secret,
        )

        self._gemini_key = cfg.get("ai_gemini_api_key")
        self._ai_enabled = cfg.get("ai_enabled", False)

    def generate_caption(self, image_path: str) -> Optional[str]:
        if dev_mode_enabled():
            logger.warning("Developer mode blocked an external AI caption request.")
            return None
        if not self._ai_enabled or not self._gemini_key:
            logger.info("AI captioning is disabled or no API key is set.")
            return None
        try:
            from google import genai
            import PIL.Image

            client = genai.Client(api_key=self._gemini_key)
            img = PIL.Image.open(image_path)
            prompt = get_config().get("ai_prompt", "Describe this image briefly.")
            model = get_config().get("ai_model", "gemini-2.5-flash")

            resp = client.models.generate_content(
                model=model,
                contents=[prompt, img],
            )
            if resp.text:
                return resp.text.strip()
            return None
        except Exception as e:
            logger.error(f"Gemini error: {e}")
            return None

    def upload_photo(self, filepath: str, caption: str, tags: list[str]) -> Tuple[bool, str]:
        if dev_mode_enabled():
            return False, "Developer mode blocks live Tumblr uploads. Restart without --dev to upload."
        try:
            resp = self.client.create_photo(
                self.blog_name,
                state="queue",
                tags=tags,
                caption=caption,
                data=filepath,
            )
            logger.debug(
                "Tumblr upload response: status=%s, id=%s, state=%s",
                resp.get("meta", {}).get("status"), resp.get("id"), resp.get("state"),
            )

            # Check for success
            if resp.get("id") and resp.get("state") in ("queued", "published"):
                return True, resp.get("display_text", "Queued successfully.")

            status = resp.get("meta", {}).get("status")
            if status == 201:
                return True, "Queued successfully."

            response_data = resp.get("response", {})
            errors = response_data.get("errors", [])
            if errors:
                return False, "; ".join(str(e) for e in errors)

            meta = resp.get("meta", {})
            return False, f"Tumblr returned {status or 'an error'}: {meta.get('msg', 'request failed')}"

        except Exception as e:
            return False, f"Exception: {str(e)}"
