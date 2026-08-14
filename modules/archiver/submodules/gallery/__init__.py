"""
Gallery sub-module for Archiver.
"""

from .ui import GalleryWidget  # ← Change to match the actual class


def register(archiver):
    widget = GalleryWidget()
    widget.set_archiver(archiver)
    archiver.add_sub_tab("gallery", widget, "🖼️ Gallery", position=0)
    return widget