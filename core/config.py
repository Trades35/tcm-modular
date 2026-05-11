"""
Central configuration manager for TCM Modular.
Ported from v0.4.0 — same API, same singleton pattern.
"""

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = Path("config.json")

DEFAULT_CONFIG = {
    "version": "0.0.0.1-beta",
    "active_profile": 0,
    "profiles": [],
    "global": {
        "limit": 1000,
        "batch": 20,       # API v2 limit
        "parallel_count": 4,
        "content_type": "all",
        "schedule_enabled": False,
        "schedule_interval": 60,
    },
    "publisher": {
        "consumer_key": "",
        "consumer_secret": "",
        "oauth_token": "",
        "oauth_secret": "",
        "queue_dir": "queue",
        "uploaded_dir": "uploaded",
        "ai_captions": {
            "enabled": False,
            "gemini_api_key": "",
            "model": "gemini-2.5-flash",
            "prompt": "Write a short, casual caption for this image. Keep it under 200 characters. No hashtags.",
        },
    },
}


class Config:
    """Central configuration manager with clean property access."""

    def __init__(self, config_path: Path = DEFAULT_CONFIG_PATH):
        self._path = config_path
        self._data: Dict = DEFAULT_CONFIG.copy()
        self._load()

    def _load(self):
        if self._path.exists():
            try:
                with open(self._path) as f:
                    loaded = json.load(f)
                self._merge(self._data, loaded)
            except Exception as e:
                logger.warning(f"Failed to load config: {e}")

    def _merge(self, base: Dict, override: Dict):
        for key, value in override.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                self._merge(base[key], value)
            else:
                base[key] = value

    def save(self):
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._path, "w") as f:
                json.dump(self._data, f, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save config: {e}")

    @property
    def version(self) -> str:
        return self._data.get("version", "0.0.0.1-beta")

    @property
    def active_profile_index(self) -> int:
        return self._data.get("active_profile", 0)

    @active_profile_index.setter
    def active_profile_index(self, value: int):
        self._data["active_profile"] = value

    @property
    def profiles(self) -> List[Dict]:
        return self._data.get("profiles", [])

    @profiles.setter
    def profiles(self, value: List[Dict]):
        self._data["profiles"] = value

    def get_active_profile(self) -> Dict:
        profiles = self.profiles
        idx = self.active_profile_index
        return profiles[idx] if 0 <= idx < len(profiles) else {}

    def get_active_blog_name(self) -> str:
        return self.get_active_profile().get("name", "")

    def get_active_output_dir(self) -> str:
        return self.get_active_profile().get("output", "tumblr_smart")

    def get_last_seen_post_id(self) -> Optional[str]:
        return self.get_active_profile().get("last_seen_post_id")

    def set_last_seen_post_id(self, post_id: str):
        profiles = self.profiles
        idx = self.active_profile_index
        if 0 <= idx < len(profiles):
            profiles[idx]["last_seen_post_id"] = post_id
            self.profiles = profiles

    @property
    def global_settings(self) -> Dict:
        return self._data.get("global", {})

    @global_settings.setter
    def global_settings(self, value: Dict):
        self._data["global"] = value

    @property
    def download_limit(self) -> int:
        return self.global_settings.get("limit", 1000)

    @property
    def batch_size(self) -> int:
        return self.global_settings.get("batch", 20)

    @property
    def parallel_count(self) -> int:
        return self.global_settings.get("parallel_count", 4)

    @property
    def content_type(self) -> str:
        return self.global_settings.get("content_type", "all")

    @property
    def schedule_enabled(self) -> bool:
        return self.global_settings.get("schedule_enabled", False)

    @property
    def schedule_interval(self) -> int:
        return self.global_settings.get("schedule_interval", 60)

    @property
    def publisher_settings(self) -> Dict:
        return self._data.get("publisher", {})

    @publisher_settings.setter
    def publisher_settings(self, value: Dict):
        self._data["publisher"] = value

    @property
    def tumblr_consumer_key(self) -> str:
        return self.publisher_settings.get("consumer_key", "")

    @property
    def tumblr_consumer_secret(self) -> str:
        return self.publisher_settings.get("consumer_secret", "")

    @property
    def tumblr_oauth_token(self) -> str:
        return self.publisher_settings.get("oauth_token", "")

    @property
    def tumblr_oauth_secret(self) -> str:
        return self.publisher_settings.get("oauth_secret", "")

    @property
    def queue_dir(self) -> str:
        return self.publisher_settings.get("queue_dir", "queue")

    @property
    def uploaded_dir(self) -> str:
        return self.publisher_settings.get("uploaded_dir", "uploaded")

    @property
    def ai_settings(self) -> Dict:
        return self.publisher_settings.get("ai_captions", {})

    @property
    def ai_enabled(self) -> bool:
        return self.ai_settings.get("enabled", False)

    @property
    def ai_gemini_api_key(self) -> str:
        return self.ai_settings.get("gemini_api_key", "")

    @property
    def ai_model(self) -> str:
        return self.ai_settings.get("model", "gemini-2.5-flash")

    @property
    def ai_prompt(self) -> str:
        return self.ai_settings.get("prompt", "Write a short, casual caption for this image.")

    @property
    def has_tumblr_keys(self) -> bool:
        return all([self.tumblr_consumer_key, self.tumblr_consumer_secret,
                    self.tumblr_oauth_token, self.tumblr_oauth_secret])

    @property
    def has_gemini_key(self) -> bool:
        return bool(self.ai_gemini_api_key)


# ── Singleton ─────────────────────────────────────────────────────

_config_instance: Optional[Config] = None


def get_config(config_path: Path = DEFAULT_CONFIG_PATH) -> Config:
    global _config_instance
    if _config_instance is None:
        _config_instance = Config(config_path)
    return _config_instance


def reload_config(config_path: Path = DEFAULT_CONFIG_PATH) -> Config:
    global _config_instance
    _config_instance = Config(config_path)
    return _config_instance