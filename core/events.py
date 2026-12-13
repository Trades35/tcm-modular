"""
Event bus for cross-module communication.

Modules emit and subscribe to named events. Subscribers never raise
into emitters — a broken subscriber is logged and skipped, never
allowed to break the publisher.

Event naming convention: "<module>.<thing_happened>", e.g.
    "archiver.download_complete"
"""

import logging
from typing import Any, Callable

logger = logging.getLogger(__name__)

_subscribers: dict[str, list[Callable[[Any], None]]] = {}


def subscribe(event_name: str, callback: Callable[[Any], None]) -> None:
    """Register a callback for an event."""
    _subscribers.setdefault(event_name, []).append(callback)


def unsubscribe(event_name: str, callback: Callable[[Any], None]) -> None:
    """Remove a callback for an event."""
    subs = _subscribers.get(event_name)
    if not subs:
        return
    try:
        subs.remove(callback)
    except ValueError:
        pass


def emit(event_name: str, data: Any = None) -> None:
    """Fire an event. Exceptions in subscribers are logged and swallowed."""
    for callback in list(_subscribers.get(event_name, [])):
        try:
            callback(data)
        except Exception:
            logger.exception("Event subscriber failed for %r", event_name)


def clear_all() -> None:
    """Remove all subscribers. For testing."""
    _subscribers.clear()