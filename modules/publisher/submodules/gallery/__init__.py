"""
Gallery sub-module for the Publisher.
Thumbnail grid with inline caption/tags editor and selective upload.
"""

from .ui import GalleryPanel


def register(publisher):
    """Register with the Publisher container."""
    widget = GalleryPanel()
    publisher.add_sub_tab("gallery", widget, "🖼️ Gallery", position=0)
    return widget