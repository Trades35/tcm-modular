"""
Centralized logging setup.

Call configure_logging() once at startup. It:
  - installs a console handler (INFO+)
  - installs a rotating file handler in the app log dir (DEBUG+)
  - quiets noisy third-party loggers

Every module just does `logger = logging.getLogger(__name__)`.
"""

import logging
import sys
from logging.handlers import RotatingFileHandler

from core.paths import app_log_dir

_LOG_FORMAT = "%(asctime)s  %(levelname)-7s  %(name)-28s  %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_configured = False


def configure_logging(debug: bool = False) -> None:
    """Idempotent — safe to call more than once."""
    global _configured
    if _configured:
        return
    _configured = True

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)

    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.DEBUG if debug else logging.INFO)
    console.setFormatter(logging.Formatter(_LOG_FORMAT, _DATE_FORMAT))
    root.addHandler(console)

    try:
        log_file = app_log_dir() / "tcm.log"
        file_handler = RotatingFileHandler(
            log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(logging.Formatter(_LOG_FORMAT, _DATE_FORMAT))
        root.addHandler(file_handler)
    except OSError:
        root.warning("Could not open log file; file logging disabled.")

    # Third-party noise control
    # OAuth libraries include consumer keys and access tokens in their
    # DEBUG messages. Keep these quiet even when the app itself is in --debug.
    for noisy in (
        "urllib3",
        "requests",
        "requests_oauthlib",
        "oauthlib",
        "PIL",
        "pytumblr",
    ):
        logging.getLogger(noisy).setLevel(logging.WARNING)
