"""
Event bus for the modular architecture.
Modules communicate through events without knowing about each other.
"""

from typing import Any, Callable, Dict, List

_subscribers: Dict[str, List[Callable]] = {}


def subscribe(event_name: str, callback: Callable):
    """Subscribe to an event. The callback receives the event data as its argument."""
    if event_name not in _subscribers:
        _subscribers[event_name] = []
    _subscribers[event_name].append(callback)


def unsubscribe(event_name: str, callback: Callable):
    """Unsubscribe from an event."""
    if event_name in _subscribers:
        try:
            _subscribers[event_name].remove(callback)
        except ValueError:
            pass


def emit(event_name: str, data: Any = None):
    """
    Emit an event to all subscribers.
    
    Usage:
        from core.events import emit
        emit("archiver.download_complete", {"images": 5, "blog": "luxdollhouse"})
    """
    for callback in _subscribers.get(event_name, []):
        try:
            callback(data)
        except Exception:
            pass  # Don't let one bad subscriber break others


def clear_all():
    """Remove all subscribers. Useful for testing."""
    _subscribers.clear()