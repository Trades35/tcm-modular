"""
Gallery sub-module for the Archiver.
Displays downloaded images in a thumbnail list.
"""

from .ui import GalleryWidget


def register(archiver):
    widget = GalleryWidget()
    archiver.add_sub_tab("gallery", widget, "🖼️ Gallery", position=1)
    return widget