"""Opt-in local diagnostics and sandbox profile tools."""


def _make_widget():
    from modules.devtools.ui import DeveloperToolsWidget
    return DeveloperToolsWidget()


manifest = {
    "name": "devtools",
    "tab_label": "🛠 Developer",
    "position": 99,
    "dev_only": True,
    "widget_class_factory": _make_widget,
}
