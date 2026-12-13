"""
Videos sub-module for the Archiver.
Displays downloaded videos in a thumbnail list.
"""

from .ui import VideosWidget


def register(archiver):
    widget = VideosWidget()
    archiver.add_sub_tab("videos", widget, "🎥 Videos", position=2)
    return widget