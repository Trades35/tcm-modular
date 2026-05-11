# tcm-modular-beta/modules/dashboard/__init__.py
"""
Module 0: Dashboard - Central overview and quick actions.
"""

from core.app import register_module
from modules.dashboard.ui import DashboardWidget


def init():
    """Register the Dashboard module with the core app."""
    register_module(
        name="dashboard",
        widget_class=DashboardWidget,
        tab_label="🏠 Dashboard",
        position=0,  # First tab!
    )