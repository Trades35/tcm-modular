"""
Main application window for TCM Modular.
Provides the tab container that modules register with.
"""

import importlib
import logging
import os
from pathlib import Path

from PySide6.QtWidgets import (
    QMainWindow,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.theme import DARK_THEME_QSS

logger = logging.getLogger(__name__)

# Registry of installed modules (loaded dynamically)
_MODULES = {}


def register_module(name: str, widget_class, tab_label: str = None, position: int = None):
    """
    Register a module to be loaded into the tab widget.
    Called by each module's init() function.
    """
    _MODULES[name] = {
        "widget_class": widget_class,
        "tab_label": tab_label or name.title(),
        "position": position if position is not None else len(_MODULES),
    }


class TCMApp(QMainWindow):
    """Main window for Tumblr Content Manager — Modular Edition."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Tumblr Content Manager — Modular Edition")
        self.setMinimumSize(1100, 800)
        self.setStyleSheet(DARK_THEME_QSS)

        self._setup_ui()
        self._load_modules()

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 8)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)

        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("Ready — v0.0.0.1-beta")

    def _load_modules(self):
        """
        Dynamically discover and load modules from the modules/ directory.
        Each module must have an init() function that registers itself.
        """
        modules_dir = Path(__file__).parent.parent / "modules"
        if not modules_dir.exists():
            logger.warning("No modules directory found")
            return

        for item in sorted(modules_dir.iterdir()):
            if item.is_dir() and not item.name.startswith("_") and not item.name.startswith("."):
                module_name = item.name
                try:
                    module = importlib.import_module(f"modules.{module_name}.__init__")
                    if hasattr(module, "init"):
                        module.init()
                        logger.info(f"Loaded module: {module_name}")
                except Exception as e:
                    logger.warning(f"Failed to load module '{module_name}': {e}")
                    import traceback
                    traceback.print_exc()

        # Sort modules by position and add to tabs
        sorted_modules = sorted(_MODULES.items(), key=lambda x: x[1]["position"])
        for name, info in sorted_modules:
            widget = info["widget_class"]()
            self.tabs.addTab(widget, info["tab_label"])
            logger.info(f"Added tab: {info['tab_label']}")

    def closeEvent(self, event):
        """Clean up modules on exit."""
        from core.events import emit
        emit("app.shutdown")
        event.accept()