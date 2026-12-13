"""
Archiver — downloads media from Tumblr blogs with smart scanning
and deduplication.

The `manifest` dict is what core.app reads to register this module
as a tab. The widget class is imported lazily inside a factory
function so that importing this package for tests (e.g. to reach
`modules.archiver.database`) doesn't force the UI to load.
"""


def _make_widget():
    from modules.archiver.ui import ArchiverWidget
    return ArchiverWidget()


manifest = {
    "name": "archiver",
    "tab_label": "📥 Archiver",
    "position": 1,
    "widget_class_factory": _make_widget,
}