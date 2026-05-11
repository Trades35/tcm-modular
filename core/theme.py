"""Dark theme stylesheet — Catppuccin Mocha."""

DARK_THEME_QSS = """
QMainWindow { background-color: #1e1e2e; }
QWidget { background-color: #1e1e2e; color: #cdd6f4; font-size: 13px; font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif; }
QLabel { color: #cdd6f4; background: transparent; }
QPushButton { background-color: #585b70; color: #cdd6f4; border: none; border-radius: 6px; padding: 8px 16px; font-weight: bold; min-height: 20px; }
QPushButton:hover { background-color: #6c7086; }
QPushButton:disabled { background-color: #313244; color: #6c7086; }
QPushButton#primaryButton { background-color: #cba6f7; color: #1e1e2e; }
QPushButton#primaryButton:hover { background-color: #d9baf8; }
QPushButton#dangerButton { background-color: #f38ba8; color: #1e1e2e; }
QLineEdit, QSpinBox, QComboBox { background-color: #313244; color: #cdd6f4; border: 1px solid #45475a; border-radius: 4px; padding: 4px 8px; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: #cba6f7; }
QCheckBox { color: #cdd6f4; spacing: 8px; }
QGroupBox { border: 1px solid #45475a; border-radius: 8px; margin-top: 12px; padding-top: 16px; color: #cdd6f4; font-weight: bold; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #cba6f7; }
QPlainTextEdit { background-color: #11111b; color: #a6adc8; border: 1px solid #45475a; border-radius: 6px; font-family: "JetBrains Mono", "Fira Code", monospace; font-size: 12px; }
QProgressBar { background-color: #313244; border: none; border-radius: 4px; text-align: center; color: #cdd6f4; height: 22px; }
QProgressBar::chunk { background-color: #cba6f7; border-radius: 4px; }
QTabWidget::pane { border: 1px solid #45475a; border-radius: 6px; background-color: #11111b; }
QTabBar::tab { background-color: #313244; color: #cdd6f4; padding: 6px 14px; border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px; }
QTabBar::tab:selected { background-color: #11111b; color: #cba6f7; }
QStatusBar { background-color: #181825; color: #a6adc8; border-top: 1px solid #313244; padding: 4px 8px; }
QScrollArea { border: none; background-color: #1e1e2e; }
QScrollBar:vertical { background-color: #1e1e2e; width: 10px; border-radius: 5px; }
QScrollBar::handle:vertical { background-color: #585b70; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QScrollBar:horizontal { background-color: #1e1e2e; height: 10px; border-radius: 5px; }
QScrollBar::handle:horizontal { background-color: #585b70; border-radius: 5px; min-width: 30px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; }
QToolTip { background-color: #313244; color: #cdd6f4; border: 1px solid #45475a; border-radius: 4px; padding: 4px 8px; }
QMenu { background-color: #1e1e2e; color: #cdd6f4; border: 1px solid #45475a; border-radius: 6px; padding: 4px; }
QMenu::item { padding: 6px 20px; border-radius: 4px; }
QMenu::item:selected { background-color: #313244; }
QHeaderView::section { background-color: #1e1e2e; color: #cba6f7; padding: 6px; border: none; font-weight: bold; }
QTableWidget { background-color: #11111b; color: #cdd6f4; border: 1px solid #45475a; border-radius: 6px; gridline-color: #313244; font-size: 12px; }
QTableWidget::item { padding: 4px 8px; }
QTableWidget::item:alternate { background-color: #181825; }
"""