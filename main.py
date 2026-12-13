#!/usr/bin/env python3
"""Tumblr Content Manager — V3. Entry point."""

import argparse
import sys

from PySide6.QtWidgets import QApplication

from core.app import TCMApp
from core.logging import configure_logging
from core.runtime import configure


def main() -> int:
    parser = argparse.ArgumentParser(description="Tumblr Content Manager")
    parser.add_argument("--debug", action="store_true", help="Enable verbose terminal logging")
    parser.add_argument("--dev", action="store_true", help="Enable developer tools and debug logging")
    args, qt_args = parser.parse_known_args()

    configure(debug=args.debug, dev=args.dev)
    configure_logging(debug=args.debug or args.dev)

    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("TCM")
    app.setOrganizationName("TCM")

    window = TCMApp()
    window.show()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
