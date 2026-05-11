"""
Module 4: Scraper
Pulls images from Reddit and Google Images with SHA-256 dedup.
"""

from core.app import register_module
from modules.scraper.ui import ScraperWidget


def init():
    """Register the Scraper module with the core app."""
    register_module(
        name="scraper",
        widget_class=ScraperWidget,
        tab_label="🔍 Scraper",
        position=3,
    )