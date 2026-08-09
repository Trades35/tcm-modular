"""
Publisher UI — container with sub-module tabs.
Controls panel on the left, QTabWidget on the right.
Sub-modules register tabs via add_sub_tab().
"""

import importlib
import os
import pkgutil
import subprocess
import platform
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.config import get_config
from core.events import emit
from .worker import PublisherWorker
from .database import PublisherDatabase


class PublisherWidget(QWidget):
    """Publisher container — hosts sub-module tabs."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self.worker = None
        self._sub_tabs = []
        self._schedule_timer = None
        self._scheduled = False

        # Gemini quota tracking
        self._requests_today = 0
        self._requests_this_minute = 0
        self._daily_limit = 20
        self._minute_limit = 5
        self._quota_reset_timer = None

        self._setup_ui()
        self._load_blog_list()
        self._load_sub_modules()

    def _setup_ui(self):
        """Build the complete Publisher UI."""
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # ── Left: Controls panel ─────────────────────────────────
        left = self._build_controls_panel()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(left)
        scroll.setMinimumWidth(100)
        scroll.setStyleSheet("QScrollArea { border: none; }")
        layout.addWidget(scroll, stretch=0)

        # ── Right: Tabbed sub-modules ────────────────────────────
        self.tab_widget = QTabWidget()
        self.tab_widget.setDocumentMode(True)
        layout.addWidget(self.tab_widget, stretch=1)

    def _build_controls_panel(self) -> QWidget:
        """Build the left controls panel."""
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)

        # ── Blog selector ──────────────────────────────────────
        blog_group = QGroupBox("Target Blog")
        blog_form = QFormLayout(blog_group)
        self.blog_combo = QComboBox()
        self.blog_combo.setMinimumWidth(180)
        blog_form.addRow("Upload to:", self.blog_combo)
        left_layout.addWidget(blog_group)

        # ── Post state ─────────────────────────────────────────
        state_group = QGroupBox("Post Options")
        state_form = QFormLayout(state_group)
        self.state_combo = QComboBox()
        self.state_combo.addItem("Queue (let Tumblr schedule)", "queue")
        self.state_combo.addItem("Draft (save as draft)", "draft")
        self.state_combo.addItem("Published (post immediately)", "published")
        state_form.addRow("Post as:", self.state_combo)
        left_layout.addWidget(state_group)

        # ── NPF toggle ─────────────────────────────────────────
        npf_group = QGroupBox("Post Format")
        npf_layout = QVBoxLayout(npf_group)
        self.npf_cb = QCheckBox("Use NPF format (recommended)")
        self.npf_cb.setToolTip(
            "NPF supports mixed media (text + images + video).\n"
            "Legacy format is image-only but faster."
        )
        self.npf_cb.setChecked(True)
        npf_layout.addWidget(self.npf_cb)
        left_layout.addWidget(npf_group)

        # ── Content Labels ─────────────────────────────────────
        label_group = QGroupBox("Content Labels")
        label_layout = QVBoxLayout(label_group)

        self.mature_combo = QComboBox()
        self.mature_combo.addItem("For Everyone", "safe")
        self.mature_combo.addItem("Mature (18+)", "adult")
        self.mature_combo.setToolTip(
            "For Everyone: no mature label\n"
            "Mature: marks post as mature"
        )
        label_layout.addWidget(self.mature_combo)

        # Sub-options (mature sub-labels)
        self.drug_cb = QCheckBox("Drug and alcohol addiction")
        self.violence_cb = QCheckBox("Violence")
        self.sexual_cb = QCheckBox("Sexual themes")

        # Initially disabled (only for Mature)
        self.drug_cb.setEnabled(False)
        self.violence_cb.setEnabled(False)
        self.sexual_cb.setEnabled(False)

        # Connect dropdown to enable/disable sub-options
        self.mature_combo.currentIndexChanged.connect(self._on_mature_changed)

        label_layout.addWidget(self.drug_cb)
        label_layout.addWidget(self.violence_cb)
        label_layout.addWidget(self.sexual_cb)

        left_layout.addWidget(label_group)

        # ── Mature Auto-Label (folder-based) ───────────────────
        mature_auto_group = QGroupBox("Mature Auto-Label")
        mature_auto_layout = QVBoxLayout(mature_auto_group)

        self.mature_auto_combo = QComboBox()
        self.mature_auto_combo.addItem("Auto (based on folder)", "auto")
        self.mature_auto_combo.addItem("Mature (18+)", "adult")
        self.mature_auto_combo.setToolTip(
            "Auto: uses folder name or 'mature:adult' in folder tags\n"
            "Mature: forces mature label on all uploads"
        )
        mature_auto_layout.addWidget(self.mature_auto_combo)

        mature_auto_info = QLabel("Folders: adult/, nsfw/, mature/, spicy/, 18plus/ → auto-labeled")
        mature_auto_info.setStyleSheet("color: #6c7086; font-size: 10px;")
        mature_auto_info.setWordWrap(True)
        mature_auto_layout.addWidget(mature_auto_info)

        left_layout.addWidget(mature_auto_group)

        # ── Queue folder ────────────────────────────────────────
        path_group = QGroupBox("Queue Folder")
        path_layout = QVBoxLayout(path_group)
        path_row = QHBoxLayout()
        self.queue_path_label = QLabel(self._get_queue_path())
        self.queue_path_label.setWordWrap(True)
        self.queue_path_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        path_row.addWidget(self.queue_path_label, stretch=1)
        browse_btn = QPushButton("...")
        browse_btn.setFixedWidth(40)
        browse_btn.clicked.connect(self._browse_queue)
        path_row.addWidget(browse_btn)
        path_layout.addLayout(path_row)
        self.open_folder_btn = QPushButton("📂 Open Queue Folder")
        self.open_folder_btn.clicked.connect(self._open_queue_folder)
        path_layout.addWidget(self.open_folder_btn)
        left_layout.addWidget(path_group)

        # ── Folder auto-tags ────────────────────────────────────
        ft_group = QGroupBox("Folder Auto-Tags")
        ft_layout = QVBoxLayout(ft_group)
        ft_help = QLabel(
            "Create subfolders in your queue folder.\n"
            "Map folder names to comma-separated tags below.\n"
            "Files in subfolders inherit these tags automatically.\n\n"
            "Add 'mature:adult' or 'mature:safe' to override.\n"
            "🆕 New folders are auto-detected and added here on scan."
        )
        ft_help.setStyleSheet("color: #6c7086; font-size: 10px;")
        ft_help.setWordWrap(True)
        ft_layout.addWidget(ft_help)

        self.folder_tags_edit = QPlainTextEdit()
        self.folder_tags_edit.setPlaceholderText(
            "folder_name: tag1, tag2, tag3\n"
            "cars: cars, luxury, lifestyle\n"
            "selfies: selfie, hot, lux-style\n"
            "adult: adult, mature, 18plus, mature:adult\n"
            "gym: fitness, workout, mature:safe"
        )
        self.folder_tags_edit.setMaximumHeight(100)
        self._load_folder_tags()
        ft_layout.addWidget(self.folder_tags_edit)

        save_ft_btn = QPushButton("💾  Save Folder Tags")
        save_ft_btn.clicked.connect(self._save_folder_tags)
        ft_layout.addWidget(save_ft_btn)

        left_layout.addWidget(ft_group)

        # ── Queue Status ────────────────────────────────────────
        status_group = QGroupBox("Queue Status")
        status_layout = QFormLayout(status_group)
        self.queued_label = QLabel("0")
        self.uploaded_label = QLabel("0")
        self.skipped_label = QLabel("0")
        status_layout.addRow("Queued:", self.queued_label)
        status_layout.addRow("Uploaded:", self.uploaded_label)
        status_layout.addRow("Skipped:", self.skipped_label)
        left_layout.addWidget(status_group)

        # ── Schedule ──────────────────────────────────────────────
        sched_group = QGroupBox("Schedule")
        sched_layout = QVBoxLayout(sched_group)

        self.schedule_cb = QCheckBox("Enable scheduled uploads")
        self.schedule_cb.toggled.connect(self._on_schedule_toggled)
        sched_layout.addWidget(self.schedule_cb)

        interval_row = QHBoxLayout()
        interval_row.addWidget(QLabel("Interval (min):"))
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(5, 1440)
        self.interval_spin.setValue(60)
        self.interval_spin.setEnabled(False)
        self.schedule_cb.toggled.connect(self.interval_spin.setEnabled)
        self.interval_spin.valueChanged.connect(self._on_interval_changed)
        interval_row.addWidget(self.interval_spin)
        sched_layout.addLayout(interval_row)

        self.countdown_label = QLabel("")
        self.countdown_label.setStyleSheet("color: #f9e2af; font-size: 12px;")
        self.countdown_label.setVisible(False)
        sched_layout.addWidget(self.countdown_label)

        left_layout.addWidget(sched_group)

        # ── Caption ─────────────────────────────────────────────
        caption_group = QGroupBox("Caption (all files)")
        caption_layout = QVBoxLayout(caption_group)
        self.caption_input = QPlainTextEdit()
        self.caption_input.setPlaceholderText(
            "Optional caption for all uploads...\n"
            "Leave empty to use AI captions if enabled."
        )
        self.caption_input.setMaximumHeight(80)
        caption_layout.addWidget(self.caption_input)
        left_layout.addWidget(caption_group)

        # ── AI Caption controls ─────────────────────────────────
        ai_group = QGroupBox("AI Captions (Gemini)")
        ai_layout = QVBoxLayout(ai_group)
        self.ai_enabled_cb = QCheckBox("Use AI-generated captions")
        self.ai_enabled_cb.setChecked(self.cfg.ai_enabled)
        self.ai_enabled_cb.stateChanged.connect(self._on_ai_toggle)
        ai_layout.addWidget(self.ai_enabled_cb)

        self.ai_status_label = QLabel(
            "● Ready" if self.cfg.has_gemini_key else "● Not configured"
        )
        status_color = "#a6e3a1" if self.cfg.has_gemini_key else "#f38ba8"
        self.ai_status_label.setStyleSheet(f"color: {status_color}; font-size: 12px;")
        ai_layout.addWidget(self.ai_status_label)

        self.ai_quota_label = QLabel("Quota: 0/20 today  •  0/5 per min")
        self.ai_quota_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        ai_layout.addWidget(self.ai_quota_label)

        ai_hint = QLabel("Configure API key in ⚙️ Settings tab")
        ai_hint.setStyleSheet("color: #6c7086; font-size: 11px;")
        ai_layout.addWidget(ai_hint)
        left_layout.addWidget(ai_group)

        # ── Action buttons ──────────────────────────────────────
        actions_group = QGroupBox("Actions")
        actions_layout = QVBoxLayout(actions_group)

        self.scan_btn = QPushButton("🔍 Scan for New Files")
        self.scan_btn.clicked.connect(self._on_scan)
        actions_layout.addWidget(self.scan_btn)

        self.upload_btn = QPushButton("📤 Upload All Queued")
        self.upload_btn.setObjectName("primaryButton")
        self.upload_btn.clicked.connect(self._on_upload)
        actions_layout.addWidget(self.upload_btn)

        self.stop_btn = QPushButton("⏹ Stop")
        self.stop_btn.setObjectName("dangerButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop)
        actions_layout.addWidget(self.stop_btn)

        self.clear_queue_btn = QPushButton("🗑 Clear Queue")
        self.clear_queue_btn.clicked.connect(self._on_clear_queue)
        actions_layout.addWidget(self.clear_queue_btn)

        left_layout.addWidget(actions_group)
        left_layout.addStretch()

        return left

    # ═══════════════════════════════════════════════════════════════
    # CONTENT LABELS
    # ═══════════════════════════════════════════════════════════════

    def _on_mature_changed(self):
        """Enable sub-options only when Mature is selected."""
        is_mature = self.mature_combo.currentData() == "adult"
        self.drug_cb.setEnabled(is_mature)
        self.violence_cb.setEnabled(is_mature)
        self.sexual_cb.setEnabled(is_mature)

    def _get_mature_sub_options(self) -> list:
        """Get the list of selected mature sub-options."""
        options = []
        if self.drug_cb.isChecked():
            options.append("drugs")
        if self.violence_cb.isChecked():
            options.append("violence")
        if self.sexual_cb.isChecked():
            options.append("sexual")
        return options

    # ═══════════════════════════════════════════════════════════════
    # FOLDER AUTO-TAGS
    # ═══════════════════════════════════════════════════════════════

    def _load_folder_tags(self):
        """Load folder-to-tag mappings from the Publisher database."""
        queue_dir = self._get_queue_path()
        db_path = Path(queue_dir).resolve().parent / "publisher.db"
        if db_path.exists():
            try:
                db = PublisherDatabase(db_path)
                db.init_tables()
                existing = db.get_folder_tags()
                db.close()
                if existing:
                    lines = [f"{k}: {v}" for k, v in existing.items()]
                    self.folder_tags_edit.setPlainText("\n".join(lines))
            except Exception:
                pass

    def _save_folder_tags(self):
        """Parse and save folder-to-tag mappings to the Publisher database."""
        raw = self.folder_tags_edit.toPlainText().strip()
        mappings = {}
        for line in raw.split("\n"):
            line = line.strip()
            if ":" in line:
                folder, tags = line.split(":", 1)
                folder = folder.strip()
                tags = tags.strip()
                if folder and tags:
                    mappings[folder] = tags

        queue_dir = self._get_queue_path()
        db_path = Path(queue_dir).resolve().parent / "publisher.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)

        try:
            db = PublisherDatabase(db_path)
            db.init_tables()
            db.set_folder_tags(mappings)
            db.close()
            QMessageBox.information(self, "Saved", f"Saved {len(mappings)} folder tag mapping(s).")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to save folder tags: {e}")

    # ═══════════════════════════════════════════════════════════════
    # SUB-MODULE REGISTRATION
    # ═══════════════════════════════════════════════════════════════

    def add_sub_tab(self, name: str, widget: QWidget, label: str, position: int = 99):
        self._sub_tabs.append((position, name, widget, label))
        self._sub_tabs.sort(key=lambda x: x[0])
        self.tab_widget.clear()
        for pos, name, w, lbl in self._sub_tabs:
            self.tab_widget.addTab(w, lbl)

    def _load_sub_modules(self):
        submodules_path = Path(__file__).parent / "submodules"
        if not submodules_path.exists():
            return

        for module_info in pkgutil.iter_modules([str(submodules_path)]):
            try:
                mod = importlib.import_module(
                    f"modules.publisher.submodules.{module_info.name}"
                )
                if hasattr(mod, "register"):
                    widget = mod.register(self)
                    if widget and hasattr(widget, "set_publisher"):
                        widget.set_publisher(self)
            except Exception as e:
                print(f"Failed to load publisher sub-module {module_info.name}: {e}")

        self._connect_sub_modules()

    def _connect_sub_modules(self):
        for _, name, widget, _ in self._sub_tabs:
            if name == "gallery" and hasattr(widget, "upload_requested"):
                widget.upload_requested.connect(self._on_queue_upload)
                break

    # ═══════════════════════════════════════════════════════════════
    # PUBLIC API FOR SUB-MODULES
    # ═══════════════════════════════════════════════════════════════

    def get_queue_path(self) -> str:
        return self._get_queue_path()

    def log_to_all(self, level: str, message: str):
        for _, _, widget, _ in self._sub_tabs:
            if hasattr(widget, "append_log"):
                widget.append_log(level, message)

    def refresh_gallery(self):
        for _, name, widget, _ in self._sub_tabs:
            if name == "gallery" and hasattr(widget, "load_directory"):
                widget.load_directory(self._get_queue_path())
                break

    # ═══════════════════════════════════════════════════════════════
    # BLOG LIST
    # ═══════════════════════════════════════════════════════════════

    def _load_blog_list(self):
        self.blog_combo.clear()
        self.blog_combo.setEnabled(False)

        try:
            from .service import PublisherService
            service = PublisherService(blog_name="")
            if service.is_ready:
                blogs = service.get_user_blogs()
                service.close()

                if blogs:
                    for blog in blogs:
                        name = blog["name"]
                        title = blog.get("title", name)
                        label = f"{title} ({name})" if title != name else name
                        if blog.get("primary"):
                            label = f"★ {label}"
                        self.blog_combo.addItem(label, name)

                    self.blog_combo.setEnabled(True)
                    return
                else:
                    service.close()
            else:
                service.close()
        except Exception:
            pass

        for p in self.cfg.profiles:
            name = p.get("name", "")
            if name:
                self.blog_combo.addItem(name, name)

        if self.blog_combo.count() == 0:
            self.blog_combo.addItem("No blogs found — check API keys")
            self.blog_combo.setEnabled(False)
        else:
            self.blog_combo.setEnabled(True)

    def _get_selected_blog(self) -> str:
        data = self.blog_combo.currentData()
        if data:
            return data
        return self.blog_combo.currentText()

    # ═══════════════════════════════════════════════════════════════
    # QUEUE PATH
    # ═══════════════════════════════════════════════════════════════

    def _browse_queue(self):
        directory = QFileDialog.getExistingDirectory(self, "Select Queue Folder", ".")
        if directory:
            pub = self.cfg.publisher_settings
            pub["queue_dir"] = directory
            self.cfg.publisher_settings = pub
            self.cfg.save()
            self.queue_path_label.setText(directory)
            self._load_folder_tags()

    def _open_queue_folder(self):
        path = self._get_queue_path()
        if os.path.exists(path):
            system = platform.system()
            if system == "Darwin":
                subprocess.Popen(["open", path])
            elif system == "Windows":
                os.startfile(path)
            else:
                subprocess.Popen(["xdg-open", path])

    def _get_queue_path(self) -> str:
        pub = self.cfg.publisher_settings
        return pub.get("queue_dir", "queue")

    def _validate_folders(self) -> bool:
        pub = self.cfg.publisher_settings
        queue = Path(pub.get("queue_dir", "queue")).resolve()
        uploaded = Path(pub.get("uploaded_dir", "uploaded")).resolve()

        if queue == uploaded:
            QMessageBox.warning(
                self,
                "Invalid Configuration",
                "Queue folder and Uploaded folder cannot be the same.\n"
                "This would create an infinite loop.\n\n"
                "Please set different directories."
            )
            return False
        return True

    # ═══════════════════════════════════════════════════════════════
    # GEMINI QUOTA
    # ═══════════════════════════════════════════════════════════════

    def _get_seconds_until_quota_reset(self) -> int:
        try:
            from datetime import datetime, timedelta
            import pytz
            pacific = pytz.timezone("America/Los_Angeles")
            now = datetime.now(pacific)
            reset = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
            return int((reset - now).total_seconds())
        except Exception:
            return 86400

    def _start_quota_reset_timer(self):
        seconds = self._get_seconds_until_quota_reset()
        self._update_quota_display()
        self._quota_reset_timer = QTimer(self)
        self._quota_reset_timer.setSingleShot(True)
        self._quota_reset_timer.timeout.connect(self._on_quota_reset)
        self._quota_reset_timer.start(seconds * 1000)

    def _on_quota_reset(self):
        self._requests_today = 0
        self._requests_this_minute = 0
        self._update_quota_display()
        self.ai_status_label.setText("● Ready (quota reset)")
        self.ai_status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")
        self.log_to_all("INFO", "🔄 Gemini daily quota reset")
        self._start_quota_reset_timer()

    def _check_gemini_status(self):
        if self.cfg.has_gemini_key and self.cfg.ai_enabled:
            self.ai_status_label.setText("● Ready")
            self.ai_status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")
            self._update_quota_display()
            if self._quota_reset_timer is None:
                self._start_quota_reset_timer()
        else:
            self.ai_status_label.setText("● Not configured")
            self.ai_status_label.setStyleSheet("color: #f38ba8; font-size: 12px;")
            if self._quota_reset_timer is not None:
                self._quota_reset_timer.stop()
                self._quota_reset_timer = None

    def _update_quota_display(self):
        seconds = self._get_seconds_until_quota_reset()
        hours = seconds // 3600
        minutes = (seconds % 3600) // 60
        self.ai_quota_label.setText(
            f"Quota: {self._requests_today}/{self._daily_limit} today  •  "
            f"{self._requests_this_minute}/{self._minute_limit} per min  •  "
            f"Resets in {hours}h {minutes:02d}m"
        )

    def _increment_request_count(self):
        self._requests_today += 1
        self._requests_this_minute += 1
        self._update_quota_display()
        QTimer.singleShot(60000, self._reset_minute_count)

        if self._requests_today >= self._daily_limit:
            self.ai_status_label.setText("● Daily limit reached")
            self.ai_status_label.setStyleSheet("color: #f38ba8;")

    def _reset_minute_count(self):
        self._requests_this_minute = 0
        self._update_quota_display()

    # ═══════════════════════════════════════════════════════════════
    # SCHEDULE
    # ═══════════════════════════════════════════════════════════════

    def _on_schedule_toggled(self, checked: bool):
        if checked:
            self._start_schedule()
        else:
            self._stop_schedule()

    def _start_schedule(self):
        interval_ms = self.interval_spin.value() * 60 * 1000
        self._schedule_timer = QTimer(self)
        self._schedule_timer.timeout.connect(self._scheduled_run)
        self._schedule_timer.start(interval_ms)
        self._scheduled = True
        self._countdown_seconds = self.interval_spin.value() * 60
        self.countdown_label.setVisible(True)
        self._update_countdown()
        self._countdown_ticker = QTimer(self)
        self._countdown_ticker.timeout.connect(self._tick_countdown)
        self._countdown_ticker.start(1000)
        self.log_to_all("INFO", f"Scheduled run every {self.interval_spin.value()} minutes (scan + upload)")

    def _stop_schedule(self):
        if self._schedule_timer:
            self._schedule_timer.stop()
            self._schedule_timer = None
        if hasattr(self, '_countdown_ticker') and self._countdown_ticker:
            self._countdown_ticker.stop()
        self._scheduled = False
        self.countdown_label.setVisible(False)
        self.log_to_all("INFO", "Schedule stopped")

    def _on_interval_changed(self, value: int):
        if self._scheduled:
            self._stop_schedule()
            self._start_schedule()

    def _scheduled_run(self):
        """Called by the scheduler timer — runs scan + upload."""
        if self.worker and self.worker.isRunning():
            self.log_to_all("WARNING", "⏰ Scheduled run skipped — worker is already running.")
            return

        # ── Step 1: Scan for new files ──────────────────────────────
        self.log_to_all("INFO", "⏰ Scheduled scan starting...")
        self._on_scan()

        # ── Step 2: Upload queued files ─────────────────────────────
        # Wait a moment for the scan to finish, then upload
        QTimer.singleShot(2000, self._scheduled_upload)

        # ── Reset countdown ──────────────────────────────────────────
        self._countdown_seconds = self.interval_spin.value() * 60
        self._update_countdown()

    def _scheduled_upload(self):
        """Called after scan finishes — runs upload."""
        self.log_to_all("INFO", "⏰ Scheduled upload starting...")
        self._on_upload()

    def _tick_countdown(self):
        self._countdown_seconds -= 1
        if self._countdown_seconds <= 0:
            self._countdown_seconds = self.interval_spin.value() * 60
        self._update_countdown()

    def _update_countdown(self):
        mins = self._countdown_seconds // 60
        secs = self._countdown_seconds % 60
        self.countdown_label.setText(f"Next run in: {mins:02d}m {secs:02d}s")

    # ═══════════════════════════════════════════════════════════════
    # ACTIONS
    # ═══════════════════════════════════════════════════════════════

    def _on_scan(self):
        blog = self._get_selected_blog()
        if not blog or blog.startswith("No "):
            QMessageBox.warning(self, "Missing Blog", "No blogs available. Check your API keys in Settings.")
            return

        if not self._validate_folders():
            return

        self._set_running(True)
        self._check_gemini_status()

        self.worker = PublisherWorker(blog_name=blog)
        self.worker.set_scan()
        self.worker.log_message.connect(self.log_to_all)
        self.worker.status_update.connect(self._update_status)
        self.worker.scan_complete.connect(self._on_scan_complete)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_scan_complete(self, files: list):
        self._set_running(False)
        self.refresh_gallery()
        self._load_folder_tags()  # Refresh the folder tags editor

    def _on_upload(self):
        blog = self._get_selected_blog()
        if not blog or blog.startswith("No "):
            QMessageBox.warning(self, "Missing Blog", "No blogs available. Check your API keys in Settings.")
            return

        if not self._validate_folders():
            return

        state = self.state_combo.currentData()
        caption = self.caption_input.toPlainText().strip() or None
        use_npf = self.npf_cb.isChecked()
        mature_override = self.mature_auto_combo.currentData()
        mature_sub_options = self._get_mature_sub_options()
        mature_label = self.mature_combo.currentData()

        ai_enabled = self.ai_enabled_cb.isChecked()
        self.cfg.ai_enabled = ai_enabled
        self.cfg.save()

        self._set_running(True)
        self._check_gemini_status()

        if ai_enabled and not caption:
            self.log_to_all("INFO", "🤖 AI captions enabled — using Gemini")

        if use_npf:
            self.log_to_all("INFO", "📦 Using NPF content block format")

        self.worker = PublisherWorker(blog_name=blog)
        self.worker.set_upload_all(
            state=state,
            caption=caption,
            use_npf=use_npf,
            mature_override=mature_override,
            mature_label=mature_label,
            mature_sub_options=mature_sub_options,
        )
        self.worker.log_message.connect(self.log_to_all)
        self.worker.progress_update.connect(
            lambda cur, tot: self.log_to_all("INFO", f"Progress: {cur}/{tot}")
        )
        self.worker.upload_complete.connect(self._on_upload_done)
        self.worker.caption_generated.connect(self._increment_request_count)
        self.worker.status_update.connect(self._update_status)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_upload_done(self, count: int):
        self._set_running(False)
        self.log_to_all("INFO", f"✅ Upload complete: {count} file(s) uploaded.")
        self.refresh_gallery()
        emit("publisher.upload_complete", {"count": count})

    def _on_queue_upload(self, items: list):
        blog = self._get_selected_blog()
        if not blog or blog.startswith("No "):
            QMessageBox.warning(self, "Missing Blog", "No blogs available. Check your API keys in Settings.")
            return

        state = self.state_combo.currentData()
        use_npf = self.npf_cb.isChecked()
        mature_override = self.mature_auto_combo.currentData()
        mature_label = self.mature_combo.currentData()
        mature_sub_options = self._get_mature_sub_options()

        self._set_running(True)
        self.log_to_all("INFO", f"Uploading {len(items)} selected file(s)...")
        if use_npf:
            self.log_to_all("INFO", "📦 Using NPF content block format")

        self.worker = PublisherWorker(blog_name=blog)
        self.worker.set_upload_selected(
            items=items,
            state=state,
            use_npf=use_npf,
            mature_override=mature_override,
            mature_label=mature_label,
            mature_sub_options=mature_sub_options,
        )
        self.worker.log_message.connect(self.log_to_all)
        self.worker.progress_update.connect(
            lambda cur, tot: self.log_to_all("INFO", f"Progress: {cur}/{tot}")
        )
        self.worker.upload_complete.connect(self._on_upload_done)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_stop(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.log_to_all("INFO", "Stopping after current upload...")

    def _on_clear_queue(self):
        reply = QMessageBox.question(
            self,
            "Clear Queue",
            "Remove all queued files from the database?\n\n"
            "(Files themselves are NOT deleted from disk.)",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            queue_dir = self._get_queue_path()
            db_path = Path(queue_dir).resolve().parent / "publisher.db"
            try:
                db = PublisherDatabase(db_path)
                db.init_tables()
                db.clear_queue()
                db.close()
                self.queued_label.setText("0")
                self.refresh_gallery()
                self.log_to_all("INFO", "Queue cleared successfully.")
            except Exception as e:
                self.log_to_all("ERROR", f"Failed to clear queue: {e}")

    def _update_status(self, status: dict):
        self.queued_label.setText(str(status.get("queued", 0)))
        self.uploaded_label.setText(str(status.get("uploaded", 0)))
        self.skipped_label.setText(str(status.get("skipped", 0)))

    def _on_error(self, message: str):
        self._set_running(False)
        self.log_to_all("ERROR", message)
        QMessageBox.critical(self, "Error", message)

    def _set_running(self, running: bool):
        self.scan_btn.setEnabled(not running)
        self.upload_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.clear_queue_btn.setEnabled(not running)

    def _on_ai_toggle(self, state):
        self.cfg.ai_enabled = bool(state)
        self.cfg.save()
        self._check_gemini_status()

    def showEvent(self, event):
        super().showEvent(event)
        self._load_blog_list()
        self._check_gemini_status()