"""
Text sub-module for the Archiver.
Browse saved text files from downloaded posts.
"""

from .ui import TextWidget


def register(archiver):
    """Register with the Archiver container."""
    widget = TextWidget()
    archiver.add_sub_tab("text", widget, "📝 Text", position=3)
    return widget