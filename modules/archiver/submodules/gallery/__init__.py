"""
Gallery sub-module for the Archiver.
Displays downloaded images in a thumbnail grid.
"""

from .ui import GalleryWidget


def register(archiver):
    """Register with the Archiver container."""
    widget = GalleryWidget()
    archiver.add_sub_tab("gallery", widget, "🖼️ Gallery", position=1)
    return widget