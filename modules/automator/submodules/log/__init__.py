"""
Log sub-module for the Automator.
Colored log display with auto-scroll and level filtering.
"""

from .ui import LogPanel


def register(automator):
    """Register with the Automator container."""
    widget = LogPanel()
    widget.set_automator(automator)
    automator.add_sub_tab("log", widget, "📝 Log", position=1)
    return widget