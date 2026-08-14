"""
Reblog Web sub-module for Archiver.
Shows visual reblog trees for posts with clickable nodes.
"""

from .ui import ReblogWebWidget


def register(archiver):
    widget = ReblogWebWidget()
    widget.set_archiver(archiver)
    archiver.add_sub_tab("reblog_web", widget, "🔗 Reblog Web", position=4)
    return widget