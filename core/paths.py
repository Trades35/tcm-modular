"""
Filesystem locations for TCM.

Settings live beside the running app so portable builds keep their
credentials and preferences with the executable. In source runs this is
the project root; in frozen builds it is the executable's directory.

Logs and caches stay in the standard platform directories
(~/.local/state/TCM/ and ~/.local/share/TCM/ on Linux) since those
are genuinely user data and shouldn't clutter the project folder.
"""

import sys
from pathlib import Path

from platformdirs import user_config_dir, user_data_dir, user_log_dir

APP_NAME = "TCM"
APP_AUTHOR = "TCM"


def app_root_dir() -> Path:
    """Directory containing the running app or source project."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def app_data_dir() -> Path:
    """User-data directory (notes cache, avatar cache)."""
    path = Path(user_data_dir(APP_NAME, APP_AUTHOR))
    path.mkdir(parents=True, exist_ok=True)
    return path


def app_log_dir() -> Path:
    """Log directory."""
    path = Path(user_log_dir(APP_NAME, APP_AUTHOR))
    path.mkdir(parents=True, exist_ok=True)
    return path


def app_config_path() -> Path:
    """Portable app settings file beside the executable or source project."""
    return app_root_dir() / "config.json"


def legacy_user_config_path() -> Path:
    """Location used by earlier V3 builds, retained for one-way migration."""
    return Path(user_config_dir(APP_NAME, APP_AUTHOR)) / "config.json"


def blog_config_path(blog_output_dir: str | Path) -> Path:
    """Per-blog config, inside its output directory."""
    return Path(blog_output_dir).resolve() / "config.json"


def blog_db_path(blog_output_dir: str | Path) -> Path:
    """Per-blog downloads database."""
    return Path(blog_output_dir).resolve() / "downloads.db"
