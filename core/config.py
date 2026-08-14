"""
Application configuration — singleton, thread-safe.
Supports blog profiles with per-blog config storage.
"""

import json
import logging
import os
import threading
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


class Config:
    """
    Singleton configuration manager.
    Stores API keys, paths, AI settings, and blog profiles.
    Each blog profile saves its config in its own output directory.
    """

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self._lock = threading.Lock()

        # Default config path (used when no active blog)
        self._config_dir = Path.cwd()
        self._config_path = self._config_dir / "config.json"

        # Default settings
        self._data = {
            # Tumblr API keys
            "tumblr_consumer_key": "",
            "tumblr_consumer_secret": "",
            "tumblr_oauth_token": "",
            "tumblr_oauth_secret": "",

            # Gemini AI
            "ai_gemini_api_key": "",
            "ai_enabled": False,
            "ai_model": "gemini-2.0-flash",
            "ai_prompt": "Describe this image in a single engaging sentence. Keep it under 200 characters. No hashtags.",

            # Blog profiles
            "profiles": [],

            # Opaque per-module settings store. Core never knows or cares
            # what's inside — each module owns its own key and its own
            # defaults via get_module_settings()/set_module_settings().
            "module_settings": {},

            # Active profile
            "active_profile": None,
        }

        # Load from disk
        self._load()

    # ── Path Management ────────────────────────────────────────────

    @property
    def config_path(self) -> Path:
        """Current config file path."""
        return self._config_path

    def set_blog_config_dir(self, blog_output_dir: str) -> None:
        """
        Point config to a blog's output directory.
        Each blog stores its own config.json alongside its downloads.
        """
        blog_dir = Path(blog_output_dir).resolve()
        blog_dir.mkdir(parents=True, exist_ok=True)

        with self._lock:
            # Save current config before switching
            self._save()

            # Switch to blog-specific config
            self._config_dir = blog_dir
            self._config_path = blog_dir / "config.json"

            # Load blog-specific config (or use defaults)
            self._load()

            logger.info(f"Config switched to: {self._config_path}")

    def set_app_config_dir(self) -> None:
        """
        Switch back to the application-level config.
        Used for global settings (API keys, profiles list).
        """
        with self._lock:
            self._save()
            self._config_dir = Path.cwd()
            self._config_path = self._config_dir / "config.json"
            self._load()
            logger.info(f"Config switched to app-level: {self._config_path}")

    # ── Load / Save ────────────────────────────────────────────────

    def _load(self) -> None:
        """Load configuration from the current config path."""
        try:
            if self._config_path.exists():
                with open(self._config_path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                # Merge loaded data with defaults (so new keys always exist)
                for key, value in loaded.items():
                    if key in self._data:
                        if isinstance(self._data[key], dict) and isinstance(value, dict):
                            self._data[key].update(value)
                        else:
                            self._data[key] = value

                # ── Legacy migration ──────────────────────────────
                # Older config.json files stored module settings as
                # top-level keys (e.g. "publisher_settings",
                # "archiver_settings"). Fold any of those into the
                # generic module_settings store so existing configs
                # (queue/uploaded paths, download settings, etc.)
                # keep working after the core-purity refactor.
                for legacy_key in list(loaded.keys()):
                    if legacy_key.endswith("_settings") and legacy_key != "module_settings":
                        module_name = legacy_key[: -len("_settings")]
                        legacy_value = loaded[legacy_key]
                        if isinstance(legacy_value, dict):
                            existing = self._data["module_settings"].setdefault(module_name, {})
                            for k, v in legacy_value.items():
                                existing.setdefault(k, v)

                logger.debug(f"Config loaded from: {self._config_path}")
            else:
                logger.debug(f"No config found at {self._config_path}, using defaults")
        except Exception as e:
            logger.warning(f"Failed to load config: {e}")

    def save(self) -> None:
        """Save current configuration to disk."""
        with self._lock:
            self._save()

    def _save(self) -> None:
        """Internal save without lock (caller must hold lock)."""
        try:
            self._config_dir.mkdir(parents=True, exist_ok=True)
            with open(self._config_path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2, default=str)
            logger.debug(f"Config saved to: {self._config_path}")
        except Exception as e:
            logger.error(f"Failed to save config: {e}")

    # ── Property Accessors ─────────────────────────────────────────

    # Tumblr API keys
    @property
    def tumblr_consumer_key(self) -> str:
        return self._data.get("tumblr_consumer_key", "")

    @tumblr_consumer_key.setter
    def tumblr_consumer_key(self, value: str):
        self._data["tumblr_consumer_key"] = value

    @property
    def tumblr_consumer_secret(self) -> str:
        return self._data.get("tumblr_consumer_secret", "")

    @tumblr_consumer_secret.setter
    def tumblr_consumer_secret(self, value: str):
        self._data["tumblr_consumer_secret"] = value

    @property
    def tumblr_oauth_token(self) -> str:
        return self._data.get("tumblr_oauth_token", "")

    @tumblr_oauth_token.setter
    def tumblr_oauth_token(self, value: str):
        self._data["tumblr_oauth_token"] = value

    @property
    def tumblr_oauth_secret(self) -> str:
        return self._data.get("tumblr_oauth_secret", "")

    @tumblr_oauth_secret.setter
    def tumblr_oauth_secret(self, value: str):
        self._data["tumblr_oauth_secret"] = value

    @property
    def has_tumblr_keys(self) -> bool:
        return bool(
            self.tumblr_consumer_key
            and self.tumblr_consumer_secret
            and self.tumblr_oauth_token
            and self.tumblr_oauth_secret
        )

    # Gemini AI
    @property
    def ai_gemini_api_key(self) -> str:
        return self._data.get("ai_gemini_api_key", "")

    @ai_gemini_api_key.setter
    def ai_gemini_api_key(self, value: str):
        self._data["ai_gemini_api_key"] = value

    @property
    def ai_enabled(self) -> bool:
        return self._data.get("ai_enabled", False)

    @ai_enabled.setter
    def ai_enabled(self, value: bool):
        self._data["ai_enabled"] = value

    @property
    def ai_model(self) -> str:
        return self._data.get("ai_model", "gemini-2.0-flash")

    @ai_model.setter
    def ai_model(self, value: str):
        self._data["ai_model"] = value

    @property
    def ai_prompt(self) -> str:
        return self._data.get("ai_prompt", "")

    @ai_prompt.setter
    def ai_prompt(self, value: str):
        self._data["ai_prompt"] = value

    @property
    def has_gemini_key(self) -> bool:
        return bool(self.ai_gemini_api_key)

    @property
    def ai_settings(self) -> dict:
        return {
            "enabled": self.ai_enabled,
            "model": self.ai_model,
            "prompt": self.ai_prompt,
            "api_key": self.ai_gemini_api_key,
        }

    @ai_settings.setter
    def ai_settings(self, value: dict):
        if "enabled" in value:
            self.ai_enabled = value["enabled"]
        if "model" in value:
            self.ai_model = value["model"]
        if "prompt" in value:
            self.ai_prompt = value["prompt"]
        if "api_key" in value:
            self.ai_gemini_api_key = value["api_key"]

    # Profiles
    @property
    def profiles(self) -> List[Dict]:
        return self._data.get("profiles", [])

    @profiles.setter
    def profiles(self, value: List[Dict]):
        self._data["profiles"] = value

    def add_profile(self, blog_name: str, output_dir: str) -> None:
        """Add a new blog profile."""
        profile = {
            "name": blog_name,
            "output_dir": str(Path(output_dir).resolve()),
        }
        profiles = self._data.get("profiles", [])
        # Don't add duplicates
        if not any(p["name"] == blog_name for p in profiles):
            profiles.append(profile)
            self._data["profiles"] = profiles
            self.save()
            logger.info(f"Profile added: {blog_name} -> {output_dir}")

    def remove_profile(self, blog_name: str) -> None:
        """Remove a blog profile."""
        profiles = self._data.get("profiles", [])
        self._data["profiles"] = [p for p in profiles if p["name"] != blog_name]
        self.save()
        logger.info(f"Profile removed: {blog_name}")

    def get_profile(self, blog_name: str) -> Optional[Dict]:
        """Get a profile by blog name."""
        for p in self.profiles:
            if p.get("name") == blog_name:
                return p
        return None

    @property
    def active_profile(self) -> Optional[str]:
        return self._data.get("active_profile")

    @active_profile.setter
    def active_profile(self, value: Optional[str]):
        self._data["active_profile"] = value

    # Generic per-module settings ─────────────────────────────────
    # Core has no idea what "publisher" or "archiver" are — modules own
    # their own settings keys and defaults entirely. This is the only
    # interface core exposes for module-specific configuration.

    def get_module_settings(self, module_name: str, defaults: Optional[Dict] = None) -> Dict:
        """
        Get the settings dict for a module, creating it from `defaults`
        the first time it's requested. Returns a *live* reference into
        the config store, so callers may mutate it in place and then
        call save() — this matches how the dict-mutation call sites in
        this codebase already work.
        """
        store = self._data.setdefault("module_settings", {})
        if module_name not in store:
            store[module_name] = dict(defaults) if defaults else {}
        elif defaults:
            # Backfill any new keys a module has added since the settings
            # were last saved, without clobbering the user's saved values.
            for k, v in defaults.items():
                store[module_name].setdefault(k, v)
        return store[module_name]

    def set_module_settings(self, module_name: str, settings: Dict) -> None:
        """Replace a module's settings wholesale."""
        self._data.setdefault("module_settings", {})[module_name] = settings


# Singleton instance getter
def get_config() -> Config:
    """Get the global Config singleton."""
    return Config()