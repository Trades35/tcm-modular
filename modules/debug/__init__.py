"""
Module: Debug
Developer monitoring and anomaly detection.
Position 99 — appears as last tab, removable from builds.
"""

from .ui import DebugWidget


def init():
    """Register with the core app."""
    from core.app import register_module
    register_module(
        name="debug",
        widget_class=DebugWidget,
        tab_label="🐛 Debug",
        position=99,
    )