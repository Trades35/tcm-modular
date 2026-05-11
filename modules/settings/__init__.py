"""
Module 1: Settings
API keys, paths, AI configuration, Test Connection.
"""

from .ui import SettingsWidget


def init():
    """Register with the core app. Called by core.app module loader."""
    from core.app import register_module
    register_module(
        name="settings",
        widget_class=SettingsWidget,
        tab_label="⚙️ Settings",
        position=4,
    )