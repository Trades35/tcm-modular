"""
Publisher — compose and publish NPF posts to Tumblr.
"""


def _make_widget():
    from modules.publisher.ui import PublisherWidget
    return PublisherWidget()


manifest = {
    "name": "publisher",
    "tab_label": "📤 Publisher",
    "position": 2,
    "widget_class_factory": _make_widget,
}