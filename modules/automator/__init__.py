"""
Module: Automator
Automated queue management — scan folders, auto-tag, upload all, scheduler.
"""

from .ui import AutomatorWidget


def init():
    """Register with the core app."""
    from core.app import register_module
    register_module(
        name="automator",
        widget_class=AutomatorWidget,
        tab_label="🤖 Automator",
        position=3,
    )