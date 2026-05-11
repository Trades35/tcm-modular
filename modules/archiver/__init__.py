"""
Module 2: Archiver
Downloads media from Tumblr blogs with smart scanning and deduplication.
"""

from .ui import ArchiverWidget


def init():
    """Register with the core app."""
    from core.app import register_module
    register_module(
        name="archiver",
        widget_class=ArchiverWidget,
        tab_label="📥 Archiver",
        position=1,
    )