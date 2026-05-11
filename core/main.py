#!/usr/bin/env python3
"""
Tumblr Content Manager — Modular Edition v0.0.0.1-beta.
Module 0: Core skeleton with event bus, config, database, and theme.
"""

import sys

from PySide6.QtWidgets import QApplication

from core.app import TCMApp


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("TCM Modular")
    app.setOrganizationName("TCM")

    window = TCMApp()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()