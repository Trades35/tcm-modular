"""
Application configuration.

Design:
  - One JSON file beside the running app holds *app-level* config:
    API keys, AI settings, blog profiles, active profile.
  - Each blog's per-blog config lives in its own output dir, in
    `config.json`, and is read/written through `BlogConfig`.
  - The singleton NEVER swaps roots. `Config` stays app-level forever.
    Per-blog state is accessed through explicit `BlogConfig` objects.

Module-specific settings (e.g. "archiver", "publisher") are stored in
a single opaque dict under `module_settings`, keyed by module name.
The core package has no knowledge of what's inside.
"""

import json
import logging
import os
import tempfile
import threading
from typing import Any

from core.paths import app_config_path, legacy_user_config_path, blog_config_path

logger = logging.getLogger(__name__)

_DEFAULTS: dict[str, Any] = {
    "tumblr_consumer_key": "",
    "tumblr_consumer_secret": "",
    "tumblr_oauth_token": "",
    "tumblr_oauth_secret": "",
    "ai_gemini_api_key": "",
    "ai_enabled": False,
    "ai_model": "gemini-2.0-flash",
    "ai_prompt": (
        "Describe this image in a single engaging sentence. "
        "Keep it under 200 characters. No hashtags."
    ),
    "profiles": [],
    "active_profile": None,
    "archiver_last_profile": None,
    "module_settings": {},
    "config_storage_version": 0,
}


class Config:
    """Thread-safe app-level config singleton."""

    _instance: "Config | None" = None
    _instance_lock = threading.Lock()

    def __new__(cls) -> "Config":
        if cls._instance is None:
            with cls._instance_lock:
                if cls._instance is None:
                    inst = super().__new__(cls)
                    inst._init()
                    cls._instance = inst
        return cls._instance

    def _init(self) -> None:
        self._lock = threading.RLock()
        self._data: dict[str, Any] = json.loads(json.dumps(_DEFAULTS))
        self._load()
        if self._data.get("config_storage_version", 0) < 1:
            # Mark the portable layout so a copied app won't later import
            # unrelated settings from the destination computer.
            self._data["config_storage_version"] = 1
            self.save()
        elif not app_config_path().exists():
            self.save()

    # ── Load / save ──────────────────────────────────────────────

    def _load(self) -> None:
        path = app_config_path()
        loaded: dict[str, Any] = {}
        if path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("Could not read config %s: %s", path, exc)
        if not isinstance(loaded, dict):
            logger.warning("Config %s must contain a JSON object", path)
            loaded = {}

        for key, value in loaded.items():
            if key in self._data:
                if isinstance(self._data[key], dict) and isinstance(value, dict):
                    self._data[key].update(value)
                elif key != "config_storage_version":
                    self._data[key] = value

        # Earlier builds preferred the OS per-user file over an adjacent
        # config. Preserve that precedence once, then record that this copy
        # is portable so it won't absorb settings from another computer.
        try:
            storage_version = int(loaded.get("config_storage_version", 0))
        except (TypeError, ValueError):
            storage_version = 0
        if storage_version < 1:
            legacy_path = legacy_user_config_path()
            if legacy_path != path and legacy_path.exists():
                try:
                    legacy = json.loads(legacy_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    logger.warning("Could not read legacy config %s: %s", legacy_path, exc)
                else:
                    if isinstance(legacy, dict):
                        for key, value in legacy.items():
                            if key not in self._data or key == "config_storage_version":
                                continue
                            if isinstance(self._data[key], dict) and isinstance(value, dict):
                                self._data[key].update(value)
                            else:
                                self._data[key] = value

    def save(self) -> None:
        path = app_config_path()
        with self._lock:
            temp_path = None
            try:
                fd, temp_name = tempfile.mkstemp(prefix=".tcm-config-", dir=path.parent)
                temp_path = temp_name
                os.chmod(temp_name, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as config_file:
                    json.dump(self._data, config_file, indent=2, default=str)
                    config_file.flush()
                    os.fsync(config_file.fileno())
                os.replace(temp_path, path)
            except OSError as exc:
                logger.error("Could not write config %s: %s", path, exc)
                if temp_path:
                    try:
                        os.unlink(temp_path)
                    except OSError:
                        pass

    # ── Generic access ───────────────────────────────────────────

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value

    # ── Convenience properties ───────────────────────────────────

    @property
    def has_tumblr_keys(self) -> bool:
        return all(
            self.get(k)
            for k in (
                "tumblr_consumer_key",
                "tumblr_consumer_secret",
                "tumblr_oauth_token",
                "tumblr_oauth_secret",
            )
        )

    @property
    def has_gemini_key(self) -> bool:
        return bool(self.get("ai_gemini_api_key"))

    @property
    def profiles(self) -> list[dict]:
        return list(self.get("profiles", []))

    def add_profile(self, name: str, output_dir: str) -> None:
        with self._lock:
            profiles = self._data.setdefault("profiles", [])
            if any(p.get("name") == name for p in profiles):
                return
            from pathlib import Path
            profiles.append(
                {"name": name, "output_dir": str(Path(output_dir).resolve())}
            )
        self.save()

    def remove_profile(self, name: str) -> None:
        with self._lock:
            self._data["profiles"] = [
                p for p in self._data.get("profiles", []) if p.get("name") != name
            ]
        self.save()

    def get_profile(self, name: str) -> dict | None:
        for p in self.profiles:
            if p.get("name") == name:
                return p
        return None

    # ── Module settings (opaque to core) ─────────────────────────

    def get_module_settings(
        self, module: str, defaults: dict | None = None
    ) -> dict:
        with self._lock:
            store = self._data.setdefault("module_settings", {})
            if module not in store:
                store[module] = dict(defaults) if defaults else {}
            elif defaults:
                for key, value in defaults.items():
                    store[module].setdefault(key, value)
            return store[module]

    def set_module_settings(self, module: str, values: dict) -> None:
        with self._lock:
            self._data.setdefault("module_settings", {})[module] = values


class BlogConfig:
    """
    Per-blog config, read from and written to the blog's output directory.

    Deliberately NOT a singleton, and deliberately separate from Config —
    creating one has no side effects on any other object.
    """

    def __init__(self, blog_name: str, output_dir: str) -> None:
        self.blog_name = blog_name
        self.output_dir = str(output_dir)
        self._path = blog_config_path(output_dir)
        self._data: dict[str, Any] = {}
        self._lock = threading.RLock()
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            self._data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Could not read blog config %s: %s", self._path, exc)

    def save(self) -> None:
        with self._lock:
            try:
                self._path.write_text(
                    json.dumps(self._data, indent=2, default=str),
                    encoding="utf-8",
                )
            except OSError as exc:
                logger.error("Could not write blog config %s: %s", self._path, exc)

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value


def get_config() -> Config:
    """Return the app-level Config singleton."""
    return Config()
