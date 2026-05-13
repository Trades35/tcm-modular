"""
Log sub-module for the Archiver.
Displays real-time download logs with color-coded levels.
"""

from .ui import LogWidget


def register(archiver):
    """Register with the Archiver container."""
    widget = LogWidget()
    archiver.add_sub_tab("log", widget, "📋 Log", position=0)
    return widget