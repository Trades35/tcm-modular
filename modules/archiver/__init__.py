"""
Module 2: Archiver
Downloads and archives Tumblr blogs using API v2.
"""

from core.app import register_module
from modules.archiver.ui import ArchiverWidget


def init():
    """Register the Archiver module with the core app."""
    register_module(
        name="archiver",
        widget_class=ArchiverWidget,
        tab_label="📥 Archiver",
        position=1,
    )