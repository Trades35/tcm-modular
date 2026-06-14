"""
Log sub-module for the Publisher.
Colored log display with auto-scroll.
"""

from .ui import LogPanel


def register(publisher):
    """Register with the Publisher container."""
    widget = LogPanel()
    publisher.add_sub_tab("log", widget, "📝 Log", position=1)
    return widget