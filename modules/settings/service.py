"""
Settings service — validates API keys, manages configuration.
Pure logic, no PySide6 dependency.
"""

import logging
from typing import Tuple

from core.config import get_config

logger = logging.getLogger(__name__)


class SettingsService:
    """Validates and manages application settings."""

    @staticmethod
    def validate_tumblr_keys(
        consumer_key: str,
        consumer_secret: str,
        oauth_token: str,
        oauth_secret: str,
    ) -> Tuple[bool, str]:
        """
        Test Tumblr API credentials by attempting to get user info.
        Returns (success, message).
        """
        if not all([consumer_key, consumer_secret, oauth_token, oauth_secret]):
            return False, "All four Tumblr API fields are required."

        try:
            import pytumblr

            client = pytumblr.TumblrRestClient(
                consumer_key,
                consumer_secret,
                oauth_token,
                oauth_secret,
            )
            # Try to get user info — lightweight API call to verify credentials
            user_info = client.info()

            if "user" in user_info:
                name = user_info["user"].get("name", "Unknown")
                blogs = user_info["user"].get("blogs", [])
                blog_names = [b.get("name", "?") for b in blogs[:3]]
                blog_list = ", ".join(blog_names) if blog_names else "no blogs found"
                return True, f"Connected as {name}. Blogs: {blog_list}"
            else:
                return False, "API responded but returned unexpected data."

        except ImportError:
            return False, "pytumblr library is not installed. Run: pip install pytumblr"
        except Exception as e:
            error_msg = str(e)
            if "401" in error_msg or "Unauthorized" in error_msg:
                return False, "Authentication failed. Check your OAuth keys."
            elif "403" in error_msg or "Forbidden" in error_msg:
                return False, "Access denied. Verify your API keys have correct permissions."
            else:
                return False, f"Connection failed: {error_msg}"

    @staticmethod
    def validate_gemini_key(api_key: str) -> Tuple[bool, str]:
        """
        Test Google Gemini API key.
        Returns (success, message).
        """
        if not api_key:
            return False, "Gemini API key is required."

        try:
            import google.generativeai as genai

            genai.configure(api_key=api_key)
            # List models to verify key works
            models = genai.list_models()

            gemini_models = [m.name for m in models if "gemini" in m.name.lower()]
            if gemini_models:
                return True, f"Connected. Available models: {len(gemini_models)}"
            else:
                return False, "No Gemini models found. Check API key permissions."

        except ImportError:
            return False, "google-generativeai library is not installed. Run: pip install google-generativeai"
        except Exception as e:
            error_msg = str(e)
            if "API_KEY_INVALID" in error_msg or "403" in error_msg:
                return False, "Invalid API key. Check your Google AI Studio key."
            else:
                return False, f"Connection failed: {error_msg}"

    @staticmethod
    def save_tumblr_keys(
        consumer_key: str,
        consumer_secret: str,
        oauth_token: str,
        oauth_secret: str,
    ) -> None:
        """Save Tumblr API keys to config."""
        cfg = get_config()
        cfg.tumblr_consumer_key = consumer_key
        cfg.tumblr_consumer_secret = consumer_secret
        cfg.tumblr_oauth_token = oauth_token
        cfg.tumblr_oauth_secret = oauth_secret
        cfg.save()
        logger.info("Tumblr API keys saved.")

    @staticmethod
    def save_gemini_key(api_key: str) -> None:
        """Save Gemini API key to config."""
        cfg = get_config()
        cfg.ai_gemini_api_key = api_key
        cfg.save()
        logger.info("Gemini API key saved.")

    @staticmethod
    def save_paths(queue_dir: str, uploaded_dir: str) -> None:
        """Save queue and uploaded folder paths to config."""
        cfg = get_config()
        cfg.publisher_settings["queue_dir"] = queue_dir
        cfg.publisher_settings["uploaded_dir"] = uploaded_dir
        cfg.save()
        logger.info("Folder paths saved.")

    @staticmethod
    def save_ai_settings(enabled: bool, model: str, prompt: str) -> None:
        """Save AI caption settings to config."""
        cfg = get_config()
        cfg.ai_enabled = enabled
        cfg.ai_model = model
        cfg.ai_prompt = prompt
        cfg.save()
        logger.info("AI settings saved.")