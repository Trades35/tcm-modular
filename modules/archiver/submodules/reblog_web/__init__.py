"""
Reblog Web sub-module for the Archiver.
Shows visual reblog trees for posts with clickable nodes.
"""

from .ui import ReblogWebWidget


def register(archiver):
    widget = ReblogWebWidget()
    archiver.add_sub_tab("reblog_web", widget, "🔗 Reblog Web", position=5)
    return widget