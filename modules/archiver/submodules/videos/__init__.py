"""
Videos sub-module for the Archiver.
Displays downloaded videos in a thumbnail grid.
"""

from .ui import VideosWidget


def register(archiver):
    """Register with the Archiver container."""
    widget = VideosWidget()
    archiver.add_sub_tab("videos", widget, "🎥 Videos", position=2)
    return widget