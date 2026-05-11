# tcm-modular-beta/modules/stats/ui.py (UPDATED)
"""Stats UI - posting pattern analysis panel."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.config import get_config
from .worker import StatsWorker


class StatsWidget(QWidget):
    """Analytics panel showing posting patterns and predictions."""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.worker = None
        self.cfg = get_config()
        self._setup_ui()
    
    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        
        # ── Controls ────────────────────────────────────────────
        controls = QHBoxLayout()
        controls.setSpacing(8)
        
        controls.addWidget(QLabel("Posts to analyze:"))
        
        self.num_spin = QSpinBox()
        self.num_spin.setRange(10, 200)
        self.num_spin.setValue(50)
        self.num_spin.setSingleStep(10)
        controls.addWidget(self.num_spin)
        
        self.refresh_btn = QPushButton("🔄 Analyze Posting Pattern")
        self.refresh_btn.setObjectName("primaryButton")
        self.refresh_btn.clicked.connect(self._on_refresh)
        controls.addWidget(self.refresh_btn)
        
        # Add a label to show current blog
        self.current_blog_label = QLabel("")
        self.current_blog_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        controls.addWidget(self.current_blog_label)
        
        controls.addStretch()
        layout.addLayout(controls)
        
        # ── Summary Cards ───────────────────────────────────────
        cards = QHBoxLayout()
        cards.setSpacing(10)
        
        self.avg_card = self._make_card("Average Gap", "--")
        cards.addWidget(self.avg_card)
        
        self.range_card = self._make_card("Range", "--")
        cards.addWidget(self.range_card)
        
        self.cycle_card = self._make_card("Cycle Pattern", "---")
        cards.addWidget(self.cycle_card)
        
        self.prediction_card = self._make_card("Next Post", "--")
        cards.addWidget(self.prediction_card)
        
        layout.addLayout(cards)
        
        # ── Timeline Table ──────────────────────────────────────
        table_group = QGroupBox("Post Timeline")
        table_layout = QVBoxLayout(table_group)
        
        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(["Time", "Post ID", "Type", "Gap"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setStyleSheet("""
            QTableWidget { 
                background-color: #11111b; 
                color: #cdd6f4; 
                border: 1px solid #45475a; 
                border-radius: 6px; 
                gridline-color: #313244; 
                font-size: 12px; 
            }
            QTableWidget::item { padding: 4px 8px; }
            QHeaderView::section { 
                background-color: #1e1e2e; 
                color: #cba6f7; 
                padding: 6px; 
                border: none; 
                font-weight: bold; 
            }
            QTableWidget::item:alternate { background-color: #181825; }
        """)
        table_layout.addWidget(self.table)
        
        layout.addWidget(table_group, stretch=1)
    
    def _make_card(self, title: str, value: str) -> QGroupBox:
        """Create a summary card widget."""
        card = QGroupBox(title)
        card.setStyleSheet("""
            QGroupBox { 
                background-color: #181825; 
                border: 1px solid #45475a; 
                border-radius: 8px; 
                padding: 12px; 
                color: #cba6f7; 
                font-weight: bold; 
            }
        """)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(8, 4, 8, 8)
        label = QLabel(value)
        label.setStyleSheet("font-size: 16px; font-weight: bold; color: #cdd6f4;")
        label.setAlignment(Qt.AlignCenter)
        label.setWordWrap(True)
        card_layout.addWidget(label)
        card._value_label = label
        return card
    
    def _get_active_blog(self) -> str:
        """Get the currently selected blog from the Archiver tab."""
        # Try to get from the Archiver tab's settings panel
        main_window = self.window()
        if hasattr(main_window, 'tabs'):
            # Find the Archiver tab
            for i in range(main_window.tabs.count()):
                tab = main_window.tabs.widget(i)
                tab_text = main_window.tabs.tabText(i)
                if "archiver" in tab_text.lower():
                    # Check if the tab has a settings_panel with get_settings
                    if hasattr(tab, 'settings_panel'):
                        settings = tab.settings_panel.get_settings()
                        blog = settings.get("blog", "")
                        if blog:
                            self.current_blog_label.setText(f"Blog: {blog}")
                            return blog
                    # Alternative: check for blog_input directly
                    elif hasattr(tab, 'settings_panel') and hasattr(tab.settings_panel, 'blog_input'):
                        blog = tab.settings_panel.blog_input.text().strip()
                        if blog:
                            self.current_blog_label.setText(f"Blog: {blog}")
                            return blog
        
        # Fallback to config
        profiles = self.cfg.profiles
        idx = self.cfg.active_profile_index
        if 0 <= idx < len(profiles):
            blog = profiles[idx].get("name", "")
            if blog:
                self.current_blog_label.setText(f"Blog: {blog}")
                return blog
        
        self.current_blog_label.setText("No blog selected")
        return ""
    
    def _on_refresh(self):
        """Fetch and display posting pattern data."""
        blog = self._get_active_blog()
        if not blog:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(
                self, 
                "No Blog Selected", 
                "Please select a blog profile in the Archiver tab first.\n\n"
                "Go to the 📥 Archiver tab, select a blog from the dropdown, "
                "then come back here and click Analyze."
            )
            return
        
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText("⏳ Analyzing...")
        
        # Reset display
        self.avg_card._value_label.setText("Analyzing...")
        self.range_card._value_label.setText("Analyzing...")
        self.cycle_card._value_label.setText("Analyzing...")
        self.prediction_card._value_label.setText("Analyzing...")
        self.table.setRowCount(0)
        
        self.worker = StatsWorker(
            blog_name=blog,
            num_posts=self.num_spin.value(),
        )
        self.worker.stats_ready.connect(self._on_stats_ready)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()
    
    def _on_stats_ready(self, data: dict):
        """Display the analysis results."""
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("🔄 Analyze Posting Pattern")
        
        if "error" in data:
            self.cycle_card._value_label.setText(f"Error")
            self.cycle_card._value_label.setToolTip(data['error'])
            self.cycle_card._value_label.setStyleSheet("font-size: 14px; font-weight: bold; color: #f38ba8;")
            return
        
        # Reset styles
        self.cycle_card._value_label.setStyleSheet("font-size: 14px; font-weight: bold; color: #cdd6f4;")
        
        # Summary cards
        if "avg_gap" in data:
            hours = int(data['avg_gap'] // 60)
            minutes = int(data['avg_gap'] % 60)
            if hours > 0:
                self.avg_card._value_label.setText(f"{hours}h {minutes}m")
            else:
                self.avg_card._value_label.setText(f"{minutes} min")
        
        if "min_gap" in data and "max_gap" in data:
            min_h = int(data['min_gap'] // 60)
            min_m = int(data['min_gap'] % 60)
            max_h = int(data['max_gap'] // 60)
            max_m = int(data['max_gap'] % 60)
            
            if max_h > 0:
                range_str = f"{min_h}h {min_m}m — {max_h}h {max_m}m"
            else:
                range_str = f"{data['min_gap']} — {data['max_gap']} min"
            self.range_card._value_label.setText(range_str)
        
        # Cycle stability
        if data.get("cycle_changed"):
            recent = data.get("recent_avg", 0)
            hours = int(recent // 60)
            minutes = int(recent % 60)
            if hours > 0:
                self.cycle_card._value_label.setText(f"⚠️ Changed (~{hours}h {minutes}m)")
            else:
                self.cycle_card._value_label.setText(f"⚠️ Changed (~{minutes} min)")
            self.cycle_card._value_label.setStyleSheet("font-size: 14px; font-weight: bold; color: #f38ba8;")
        elif "recent_avg" in data:
            recent = data['recent_avg']
            hours = int(recent // 60)
            minutes = int(recent % 60)
            if hours > 0:
                self.cycle_card._value_label.setText(f"Stable (~{hours}h {minutes}m)")
            else:
                self.cycle_card._value_label.setText(f"Stable (~{minutes} min)")
            self.cycle_card._value_label.setStyleSheet("font-size: 14px; font-weight: bold; color: #a6e3a1;")
        else:
            self.cycle_card._value_label.setText("Insufficient data")
        
        # Prediction
        if "next_post_time" in data:
            mins = data.get("minutes_until_next", 0)
            if mins > 0:
                hours = mins // 60
                minutes = mins % 60
                if hours > 0:
                    self.prediction_card._value_label.setText(f"{data['next_post_time'].split()[1]}\n(in {hours}h {minutes}m)")
                else:
                    self.prediction_card._value_label.setText(f"{data['next_post_time'].split()[1]}\n(in {minutes}m)")
                self.prediction_card._value_label.setStyleSheet("font-size: 14px; font-weight: bold; color: #a6e3a1;")
            else:
                self.prediction_card._value_label.setText(f"{data['next_post_time'].split()[1]}\n(overdue)")
                self.prediction_card._value_label.setStyleSheet("font-size: 14px; font-weight: bold; color: #f38ba8;")
        
        # Timeline table
        timeline = data.get("timeline", [])
        self.table.setRowCount(len(timeline))
        for i, entry in enumerate(timeline):
            self.table.setItem(i, 0, QTableWidgetItem(entry["time"]))
            self.table.setItem(i, 1, QTableWidgetItem(entry["post_id"]))
            self.table.setItem(i, 2, QTableWidgetItem(entry["type"]))
            
            gap_str = f"{entry['gap']} min" if entry["gap"] is not None else "—"
            gap_item = QTableWidgetItem(gap_str)
            
            # Color-code gaps
            if entry["gap"] is not None:
                if entry["gap"] <= 30:
                    gap_item.setForeground(Qt.GlobalColor(6))  # Green - frequent
                elif entry["gap"] >= 720:  # 12 hours
                    gap_item.setForeground(Qt.GlobalColor(4))  # Red - infrequent
                elif entry["gap"] >= 1440:  # 24 hours
                    gap_item.setForeground(Qt.GlobalColor(4))
                    gap_item.setBackground(Qt.GlobalColor(13))
            self.table.setItem(i, 3, gap_item)
        
        # Auto-resize rows
        self.table.resizeRowsToContents()
    
    def _on_error(self, message: str):
        """Handle API errors."""
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("🔄 Retry")
        self.cycle_card._value_label.setText(f"Error")
        self.cycle_card._value_label.setToolTip(message)
        self.cycle_card._value_label.setStyleSheet("font-size: 12px; color: #f38ba8;")
    
    def showEvent(self, event):
        """Update the blog label when tab becomes visible."""
        super().showEvent(event)
        self._get_active_blog()  # This updates the label