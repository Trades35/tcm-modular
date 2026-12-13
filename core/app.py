"""
Main application window.

Discovers and loads modules from `modules/`. Each module exposes a
`manifest` dict at package level. The manifest may provide either a
`widget_class` (a QWidget subclass) or a `widget_class_factory` (a
callable that returns a QWidget instance). The factory form is
preferred — it lets the module import its UI lazily, so that importing
the module package for tests doesn't force PySide6 to load.

The loader imports each `modules.<name>`, reads `manifest`, and adds a
tab. Modules with no manifest or a failing import are logged and
skipped — one broken module never takes down the app.
"""

import importlib
import logging
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import (
    QMainWindow,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.events import emit
from core.paths import app_log_dir
from core.runtime import dev_mode_enabled
from core.theme import DARK_THEME_QSS

logger = logging.getLogger(__name__)

# PyInstaller packages feature modules inside its Python archive, which is not
# a normal directory that can be enumerated with Path.iterdir(). Keep the
# built-in module names explicit so frozen builds can discover their tabs.
_BUILTIN_MODULES = ("archiver", "automator", "devtools", "publisher", "settings")


def _modules_root() -> Path:
    return Path(__file__).resolve().parent.parent / "modules"


def _discover_manifests() -> list[dict[str, Any]]:
    """Import every module package and collect manifests."""
    manifests: list[dict[str, Any]] = []
    if getattr(sys, "frozen", False):
        module_names = _BUILTIN_MODULES
    else:
        root = _modules_root()
        if not root.exists():
            logger.warning("No modules directory at %s", root)
            return []
        module_names = tuple(
            entry.name
            for entry in sorted(root.iterdir())
            if entry.is_dir() and not entry.name.startswith(("_", "."))
        )

    for module_name in module_names:
        try:
            mod = importlib.import_module(f"modules.{module_name}")
        except Exception:
            logger.exception("Failed to import module %r", module_name)
            continue

        manifest = getattr(mod, "manifest", None)
        if not isinstance(manifest, dict):
            logger.warning("Module %r has no manifest — skipping", module_name)
            continue
        if manifest.get("dev_only") and not dev_mode_enabled():
            continue
        if "widget_class" not in manifest and "widget_class_factory" not in manifest:
            logger.warning(
                "Module %r manifest missing widget_class / widget_class_factory",
                module_name,
            )
            continue

        manifest.setdefault("name", module_name)
        manifest.setdefault("position", 99)
        manifest.setdefault("tab_label", module_name.title())
        manifests.append(manifest)

    manifests.sort(key=lambda m: m["position"])
    return manifests


class TCMApp(QMainWindow):
    """Top-level window."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Tumblr Content Manager")
        self.setMinimumSize(1100, 800)
        self.setStyleSheet(DARK_THEME_QSS)

        self._setup_ui()
        self._load_modules()

    def _setup_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 8)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)

        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("DEV MODE ACTIVE — use the sandbox for experiments" if dev_mode_enabled() else "Ready")

        # Menu bar
        menu = self.menuBar()
        tools_menu = menu.addMenu("Tools")
        open_log = tools_menu.addAction("📂 Open Log Folder")
        open_log.triggered.connect(self._open_log_folder)

    def _open_log_folder(self) -> None:
        """Open the app log directory in the OS file manager."""
        path = str(app_log_dir())
        system = platform.system()
        try:
            if system == "Darwin":
                subprocess.Popen(["open", path])
            elif system == "Windows":
                os.startfile(path)  # noqa: S606
            else:
                subprocess.Popen(["xdg-open", path])
        except OSError:
            logger.exception("Could not open log folder %s", path)

    def _load_modules(self) -> None:
        manifests = _discover_manifests()
        for manifest in manifests:
            try:
                factory = manifest.get("widget_class_factory")
                widget_class = manifest.get("widget_class")
                if factory is not None:
                    widget = factory()
                elif widget_class is not None:
                    widget = widget_class()
                else:
                    logger.warning(
                        "Module %r has neither widget_class nor widget_class_factory",
                        manifest["name"],
                    )
                    continue
            except Exception:
                logger.exception(
                    "Failed to construct widget for module %r", manifest["name"]
                )
                continue
            self.tabs.addTab(widget, manifest["tab_label"])
            logger.info("Loaded module: %s", manifest["name"])

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        emit("app.shutdown")
        event.accept()
