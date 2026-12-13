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
            from google import genai
            client = genai.Client(api_key=api_key)
            # Note: Listing models requires a valid API key. If it fails, the key is invalid.
            models = client.models.list()

            gemini_models = [m.name for m in models if "gemini" in m.name.lower()]
            if gemini_models:
                return True, f"Connected. Available models: {len(gemini_models)}"
            else:
                return False, "No Gemini models found. Check API key permissions."

        except ImportError:
            return False, "google-genai library is not installed. Run: pip install google-genai"
        except Exception as e:
            details = getattr(e, "details", None)
            error_body = details.get("error", details) if isinstance(details, dict) else {}
            api_code = getattr(e, "code", None) or error_body.get("code")
            api_status = getattr(e, "status", None) or error_body.get("status")
            message = getattr(e, "message", None) or error_body.get("message") or str(e)

            reasons = []
            for detail in error_body.get("details", []) if isinstance(error_body, dict) else []:
                if isinstance(detail, dict) and detail.get("reason"):
                    reasons.append(str(detail["reason"]))
            reason = ", ".join(dict.fromkeys(reasons))

            # Never let a credential appear in the Settings status or diagnostic log.
            message = str(message).replace(api_key, "[REDACTED]")
            reason = reason.replace(api_key, "[REDACTED]")
            logger.warning(
                "Gemini connection check rejected: code=%s status=%s reason=%s message=%s",
                api_code, api_status, reason or "unknown", message,
            )

            combined = f"{reason} {message}".lower()
            if "api_key_invalid" in combined or "api key not valid" in combined:
                return False, "Google reports this Gemini API key as invalid. Check that it was copied correctly and is active."
            if api_code == 403 or str(api_status).upper() == "PERMISSION_DENIED":
                explanation = message or "Google denied access to this Gemini API request."
                return False, (
                    f"Google denied Gemini access (403): {explanation} "
                    "Check the Google AI Studio project status, API key restrictions, verification, and billing."
                )
            if api_code == 401 or str(api_status).upper() == "UNAUTHENTICATED":
                return False, f"Google did not authenticate this Gemini API key: {message}"
            return False, f"Gemini connection failed ({api_code or 'no status'}): {message}"

    @staticmethod
    def save_tumblr_keys(
        consumer_key: str,
        consumer_secret: str,
        oauth_token: str,
        oauth_secret: str,
    ) -> None:
        """Save Tumblr API keys to config."""
        cfg = get_config()
        cfg.set("tumblr_consumer_key", consumer_key)
        cfg.set("tumblr_consumer_secret", consumer_secret)
        cfg.set("tumblr_oauth_token", oauth_token)
        cfg.set("tumblr_oauth_secret", oauth_secret)
        cfg.save()
        logger.info("Tumblr API keys saved.")

    @staticmethod
    def save_gemini_key(api_key: str) -> None:
        """Save Gemini API key to config."""
        cfg = get_config()
        cfg.set("ai_gemini_api_key", api_key)
        cfg.save()
        logger.info("Gemini API key saved.")

    @staticmethod
    def save_ai_settings(enabled: bool, model: str, prompt: str) -> None:
        """Save AI caption settings to config."""
        cfg = get_config()
        cfg.set("ai_enabled", enabled)
        cfg.set("ai_model", model)
        cfg.set("ai_prompt", prompt)
        cfg.save()
        logger.info("AI settings saved.")