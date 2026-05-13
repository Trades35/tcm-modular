"""
Stats sub-module for the Archiver.
Per-blog analytics with charts.
"""

from .ui import StatsWidget


def register(archiver):
    """Register with the Archiver container."""
    widget = StatsWidget()
    archiver.add_sub_tab("stats", widget, "📊 Stats", position=4)
    return widget