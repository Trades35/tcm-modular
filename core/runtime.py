"""Runtime flags selected from command-line options."""

_debug = False
_dev = False


def configure(*, debug: bool = False, dev: bool = False) -> None:
    global _debug, _dev
    _dev = bool(dev)
    _debug = bool(debug or dev)


def debug_enabled() -> bool:
    return _debug


def dev_mode_enabled() -> bool:
    return _dev
