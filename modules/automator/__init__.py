"""Automator — bulk upload queue with AI captions."""

def _make_widget():
    from modules.automator.ui import AutomatorWidget
    return AutomatorWidget()

manifest = {
    "name": "automator",
    "tab_label": "🤖 Automator",
    "position": 3,
    "widget_class_factory": _make_widget,
}