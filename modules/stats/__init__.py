# tcm-modular-beta/modules/stats/__init__.py
"""
Module 4: Stats - Posting pattern analytics for archived blogs.
"""

from core.app import register_module
from modules.stats.ui import StatsWidget


def init():
    """Register the Stats module with the core app."""
    register_module(
        name="stats",
        widget_class=StatsWidget,
        tab_label="📊 Analytics",
        position=4,  # After Scraper (3), before Settings (5)
    )