"""
Module 1: Settings
Handles API keys, paths, and AI configuration.
"""

from core.app import register_module
from .ui import SettingsWidget


def init():
    """Register the Settings module with the core app."""
    register_module(
        name="settings",
        widget_class=SettingsWidget,
        tab_label="⚙️ Settings",
        position=5,
    )