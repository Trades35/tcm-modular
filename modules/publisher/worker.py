"""
Publisher workers — QThread wrappers for posting and AI captions.

All workers follow the same signal contract:
    log_message(str, str)      — level, message
    error_occurred(str)        — fatal error
    finished()                 — done (success or fail)

Plus worker-specific signals for results.
"""

import logging
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from core.config import get_config
from core.runtime import dev_mode_enabled
from modules.publisher.service import PublisherService

logger = logging.getLogger(__name__)


class PostWorker(QThread):
    """Sends an NPF payload to Tumblr in the background."""

    log_message = Signal(str, str)
    error_occurred = Signal(str)
    post_complete = Signal(bool, str)  # (success, error_message_or_empty)

    def __init__(self, blog_name: str, payload: dict, media_files: dict[str, Path] | None = None):
        super().__init__()
        self.blog_name = blog_name
        self.payload = payload
        self.media_files = media_files or {}

    def run(self) -> None:
        try:
            if dev_mode_enabled():
                message = "Developer mode blocks live Tumblr posts. Restart without --dev to publish."
                self.log_message.emit("WARNING", message)
                self.post_complete.emit(False, message)
                return
            service = PublisherService(blog_name=self.blog_name)
            if not service.is_ready:
                self.post_complete.emit(False, "Tumblr API keys not configured.")
                return

            self.log_message.emit(
                "INFO",
                f"📤 Posting to {self.blog_name} "
                f"({'multipart' if self.media_files else 'JSON'})...",
            )

            success, error = service.post_npf(self.payload, self.media_files)
            self.post_complete.emit(success, error)

            if success:
                self.log_message.emit("INFO", "✅ Post published successfully.")
            else:
                self.log_message.emit("ERROR", f"❌ Post failed: {error}")

        except Exception as exc:
            logger.exception("Fatal error in PostWorker")
            self.error_occurred.emit(str(exc))
            self.post_complete.emit(False, str(exc))


class AICaptionWorker(QThread):
    """Generates an AI caption for an image using Gemini."""

    log_message = Signal(str, str)
    error_occurred = Signal(str)
    caption_ready = Signal(str, str)  # (image_path, caption_text)

    def __init__(self, image_path: str):
        super().__init__()
        self.image_path = image_path

    def run(self) -> None:
        cfg = get_config()
        if dev_mode_enabled():
            self.log_message.emit("WARNING", "Developer mode blocks external AI caption requests.")
            self.caption_ready.emit(self.image_path, "")
            return
        if not cfg.ai_enabled or not cfg.has_gemini_key:
            self.caption_ready.emit(self.image_path, "")
            return

        api_key = cfg.get("ai_gemini_api_key")
        model_name = cfg.get("ai_model", "gemini-2.0-flash")
        prompt = cfg.get("ai_prompt", "Describe this image beautifully.")

        self.log_message.emit("INFO", f"🤖 Generating caption for {Path(self.image_path).name}...")

        try:
            from google import genai
            from PIL import Image

            client = genai.Client(api_key=api_key)
            img = Image.open(self.image_path)

            # Simple retry loop for transient API hiccups
            for attempt in range(3):
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=[prompt, img],
                    )
                    if response and response.text:
                        caption = response.text.strip().replace('"', "")
                        if len(caption) > 300:
                            caption = caption[:297] + "..."
                        self.caption_ready.emit(self.image_path, caption)
                        self.log_message.emit("INFO", f"✨ Caption generated: {caption[:50]}...")
                        return
                except Exception as exc:
                    if attempt == 2:
                        raise
                    self.log_message.emit("WARNING", f"Gemini attempt {attempt + 1} failed: {exc}")
                    import time
                    time.sleep(2 ** attempt)

            self.caption_ready.emit(self.image_path, "")

        except ImportError:
            self.error_occurred.emit("google-genai package not installed.")
            self.caption_ready.emit(self.image_path, "")
        except Exception as exc:
            logger.exception("AI Caption generation failed")
            self.error_occurred.emit(f"AI caption failed: {exc}")
            self.caption_ready.emit(self.image_path, "")
