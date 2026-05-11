"""
QThread worker for Settings module — runs API validation off the main thread.
"""

import logging

from PySide6.QtCore import QThread, Signal

from .service import SettingsService

logger = logging.getLogger(__name__)


class SettingsWorker(QThread):
    """Background worker for testing API connections."""

    # Signals
    validation_complete = Signal(str, bool, str)  # (service_name, success, message)
    error_occurred = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._service_name = ""
        self._keys = {}

    def set_tumblr_test(
        self,
        consumer_key: str,
        consumer_secret: str,
        oauth_token: str,
        oauth_secret: str,
    ):
        """Configure worker to test Tumblr credentials."""
        self._service_name = "Tumblr"
        self._keys = {
            "consumer_key": consumer_key,
            "consumer_secret": consumer_secret,
            "oauth_token": oauth_token,
            "oauth_secret": oauth_secret,
        }

    def set_gemini_test(self, api_key: str):
        """Configure worker to test Gemini credentials."""
        self._service_name = "Gemini"
        self._keys = {"api_key": api_key}

    def run(self):
        """Execute the validation in background thread."""
        try:
            if self._service_name == "Tumblr":
                success, message = SettingsService.validate_tumblr_keys(
                    self._keys["consumer_key"],
                    self._keys["consumer_secret"],
                    self._keys["oauth_token"],
                    self._keys["oauth_secret"],
                )
            elif self._service_name == "Gemini":
                success, message = SettingsService.validate_gemini_key(
                    self._keys["api_key"]
                )
            else:
                self.error_occurred.emit("Unknown service type")
                return

            self.validation_complete.emit(self._service_name, success, message)

        except Exception as e:
            logger.exception("Settings worker error")
            self.error_occurred.emit(str(e))