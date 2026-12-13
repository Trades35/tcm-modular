"""
Stats sub-module for the Archiver.
Per-blog analytics with card-based layout.
"""

from .ui import StatsWidget


def register(archiver):
    widget = StatsWidget()
    archiver.add_sub_tab("stats", widget, "📊 Stats", position=4)
    return widget