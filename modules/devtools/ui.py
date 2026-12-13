"""Read-only diagnostics and the isolated development archive profile."""

import importlib.metadata
import platform
import sqlite3
import sys
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import QUrl, qVersion
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.config import get_config
from core.paths import app_data_dir, app_log_dir, app_root_dir
from core.runtime import dev_mode_enabled


class DeveloperToolsWidget(QWidget):
    """Diagnostics deliberately omit secret values and never post content."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_ui()
        self.refresh_diagnostics()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        banner = QLabel(
            "Developer mode is active. Archive runs use a separate local sandbox; "
            "Automator uploads and Publisher posts are disabled."
        )
        banner.setWordWrap(True)
        banner.setStyleSheet("color: #f9e2af; font-weight: bold; padding: 8px;")
        layout.addWidget(banner)

        group = QGroupBox("Diagnostics (secret values are never included)")
        group_layout = QVBoxLayout(group)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        group_layout.addWidget(self.report)
        layout.addWidget(group, stretch=1)

        buttons = QHBoxLayout()
        refresh = QPushButton("Refresh diagnostics")
        refresh.clicked.connect(self.refresh_diagnostics)
        buttons.addWidget(refresh)
        self.sandbox_button = QPushButton("Create / open dev sandbox")
        self.sandbox_button.clicked.connect(self.create_sandbox)
        buttons.addWidget(self.sandbox_button)
        buttons.addStretch()
        layout.addLayout(buttons)

        self.sandbox_label = QLabel("")
        self.sandbox_label.setWordWrap(True)
        layout.addWidget(self.sandbox_label)

    @staticmethod
    def _package_version(name: str) -> str:
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            return "not installed"

    @staticmethod
    def _pyside_version() -> str:
        try:
            return importlib.metadata.version("PySide6")
        except importlib.metadata.PackageNotFoundError:
            parts = []
            for name in ("PySide6-Essentials", "PySide6-Addons"):
                try:
                    parts.append(f"{name.removeprefix('PySide6-')} {importlib.metadata.version(name)}")
                except importlib.metadata.PackageNotFoundError:
                    continue
            return ", ".join(parts) if parts else "not installed"

    @staticmethod
    def sandbox_path() -> Path:
        return app_data_dir() / "dev_sandbox" / "archive"

    def refresh_diagnostics(self):
        cfg = get_config()
        active = cfg.get("archiver_last_profile") or cfg.get("active_profile") or "(none)"
        profile = cfg.get_profile(active) if active != "(none)" else None
        if dev_mode_enabled():
            output_dir = self.sandbox_path()
        else:
            output_dir = Path(profile["output_dir"]) if profile and profile.get("output_dir") else None
        db_path = output_dir / "downloads.db" if output_dir else None
        db_summary = "No active archive database"
        if db_path and db_path.is_file():
            try:
                uri = "file:" + quote(str(db_path.resolve()), safe="/") + "?mode=ro"
                with sqlite3.connect(uri, uri=True, timeout=2) as conn:
                    images = conn.execute("SELECT COUNT(*) FROM downloaded_images").fetchone()[0]
                    videos = conn.execute("SELECT COUNT(*) FROM downloaded_videos").fetchone()[0]
                    posts = conn.execute("SELECT COUNT(*) FROM processed_posts").fetchone()[0]
                db_summary = f"{images} images, {videos} videos, {posts} processed posts"
            except sqlite3.Error as exc:
                db_summary = f"Could not read archive database: {exc}"

        lines = [
            "TCM diagnostics",
            f"App folder: {app_root_dir()}",
            f"Python: {sys.version.split()[0]}",
            f"Platform: {platform.platform()}",
            f"PySide6: {self._pyside_version()}",
            f"Qt runtime: {qVersion()}",
            f"pytumblr: {self._package_version('pytumblr')}",
            f"requests: {self._package_version('requests')}",
            f"Pillow: {self._package_version('Pillow')}",
            f"google-genai: {self._package_version('google-genai')}",
            f"Tumblr credentials configured: {'yes' if cfg.has_tumblr_keys else 'no'}",
            f"Gemini credential configured: {'yes' if cfg.has_gemini_key else 'no'}",
            f"Active archive profile: {active}",
            f"Archive database: {db_summary}",
            f"Log folder: {app_log_dir()}",
            f"Dev sandbox: {self.sandbox_path()}",
        ]
        self.report.setPlainText("\n".join(lines))

    def create_sandbox(self):
        path = self.sandbox_path()
        path.mkdir(parents=True, exist_ok=True)
        for folder in ("images", "videos", "text"):
            (path / folder).mkdir(exist_ok=True)
        self.sandbox_label.setText(
            f"Sandbox ready: {path}\nSelect a blog in Archiver; dev mode redirects its output here."
        )
        self.refresh_diagnostics()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
