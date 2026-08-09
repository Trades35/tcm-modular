"""
Module 2: Publisher
Uploads images to Tumblr with AI captions and queue management.
"""

from .ui import PublisherWidget


def init():
    """Register with the core app."""
    from core.app import register_module
    register_module(
        name="publisher",
        widget_class=PublisherWidget,
        tab_label="📤 Publisher",
        position=2,
    )