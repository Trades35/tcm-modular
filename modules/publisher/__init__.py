"""
Module 3: Publisher
Uploads images to Tumblr with AI captions and queue management.
"""

from core.app import register_module
from modules.publisher.ui import PublisherWidget


def init():
    """Register the Publisher module with the core app."""
    register_module(
        name="publisher",
        widget_class=PublisherWidget,
        tab_label="📤 Publisher",
        position=2,
    )