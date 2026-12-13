"""
Settings — API keys, AI configuration.
"""


def _make_widget():
    from modules.settings.ui import SettingsWidget
    return SettingsWidget()


manifest = {
    "name": "settings",
    "tab_label": "⚙️ Settings",
    "position": 5,
    "widget_class_factory": _make_widget,
}