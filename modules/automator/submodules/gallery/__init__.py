"""
Gallery sub-module for the Automator.
Thumbnail grid with inline caption/tags editor and selective upload.
"""

from .ui import GalleryWidget


def register(automator):
    """Register with the Automator container."""
    widget = GalleryWidget()
    widget.set_automator(automator)
    automator.add_sub_tab("gallery", widget, "🖼️ Gallery", position=0)
    return widget