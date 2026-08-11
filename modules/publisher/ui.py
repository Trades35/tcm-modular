"""
Publisher UI — unified NPF publisher with manual post creator only.
"""

import os
import platform
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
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
from .worker import PublisherWorker
from .npf import NPFBuilder


class PublisherWidget(QWidget):
    """Publisher — manual NPF post creator with drag-and-drop."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self.worker = None
        self._uploaded_media = []  # Store uploaded media blocks
        self._schedule_timer = None
        self._scheduled = False

        self._setup_ui()
        self._load_blog_list()

    def _setup_ui(self):
        """Build the manual post UI."""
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

        # ── Right: Post Creator ──────────────────────────────────
        right = self._build_post_creator()
        layout.addWidget(right, stretch=1)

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

        self.drug_cb.setEnabled(False)
        self.violence_cb.setEnabled(False)
        self.sexual_cb.setEnabled(False)

        self.mature_combo.currentIndexChanged.connect(self._on_mature_changed)

        label_layout.addWidget(self.drug_cb)
        label_layout.addWidget(self.violence_cb)
        label_layout.addWidget(self.sexual_cb)

        left_layout.addWidget(label_group)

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

        self.ai_quota_label = QLabel("Quota: loading...")
        self.ai_quota_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        ai_layout.addWidget(self.ai_quota_label)

        ai_hint = QLabel("Configure API key in ⚙️ Settings tab")
        ai_hint.setStyleSheet("color: #6c7086; font-size: 11px;")
        ai_layout.addWidget(ai_hint)
        left_layout.addWidget(ai_group)

        # ── Stop button ─────────────────────────────────────────
        actions_group = QGroupBox("Actions")
        actions_layout = QVBoxLayout(actions_group)

        self.stop_btn = QPushButton("⏹  Stop")
        self.stop_btn.setObjectName("dangerButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop)
        actions_layout.addWidget(self.stop_btn)

        left_layout.addWidget(actions_group)
        left_layout.addStretch()

        return left

    def _build_post_creator(self) -> QWidget:
        """Build the manual post creator."""
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # ── Title ──────────────────────────────────────────────
        title_layout = QHBoxLayout()
        title_layout.addWidget(QLabel("Title:"))
        self.title_input = QPlainTextEdit()
        self.title_input.setPlaceholderText("Post title (optional)")
        self.title_input.setMaximumHeight(60)
        title_layout.addWidget(self.title_input)
        layout.addLayout(title_layout)

        # ── Body ────────────────────────────────────────────────
        body_label = QLabel("Body (drag & drop images/videos here):")
        layout.addWidget(body_label)
        self.body_input = QPlainTextEdit()
        self.body_input.setPlaceholderText(
            "Write your post here...\n\n"
            "Drop image/video files into this area to add them inline."
        )
        self.body_input.setAcceptDrops(True)
        self.body_input.setMinimumHeight(300)
        layout.addWidget(self.body_input, stretch=1)

        # ── Drag/drop handlers ──────────────────────────────────
        def body_dragEnterEvent(e):
            if e.mimeData().hasUrls():
                e.acceptProposedAction()

        def body_dropEvent(e):
            if not e.mimeData().hasUrls():
                return
            for url in e.mimeData().urls():
                file_path = url.toLocalFile()
                if not file_path:
                    continue

                fp = Path(file_path)
                if not fp.is_file():
                    self.status_label.setText(f"❌ Not a file: {fp.name}")
                    continue

                from .service import PublisherService
                service = PublisherService(blog_name=self._get_selected_blog())
                if not service.is_ready:
                    self.status_label.setText("❌ API keys not configured.")
                    service.close()
                    return

                identifier = f"file{len(self._uploaded_media)}"
                ext = fp.suffix.lower()
                is_video = ext in (".mp4", ".webm", ".mov")
                mime_map = {
                    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                    ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp",
                    ".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime",
                }
                mime = mime_map.get(ext, "image/jpeg")

                if is_video:
                    block = {"type": "video", "media": {"identifier": identifier, "type": mime}}
                else:
                    block = {"type": "image", "media": [{"identifier": identifier, "type": mime}]}

                marker = f"\n[Media: {fp.name}]\n"
                self.body_input.insertPlainText(marker)
                self._uploaded_media.append({
                    'marker': marker,
                    'identifier': identifier,
                    'file_path': str(fp),
                    'block': block,
                })
                self.status_label.setText(f"✅ Added: {fp.name}")
                service.close()

            e.acceptProposedAction()

        self.body_input.dragEnterEvent = body_dragEnterEvent
        self.body_input.dropEvent = body_dropEvent

        # ── Tags ──────────────────────────────────────────────
        tags_layout = QHBoxLayout()
        tags_layout.addWidget(QLabel("Tags:"))
        self.tags_input = QPlainTextEdit()
        self.tags_input.setPlaceholderText("tag1, tag2, tag3")
        self.tags_input.setMaximumHeight(40)
        tags_layout.addWidget(self.tags_input)
        layout.addLayout(tags_layout)

        # ── Post button ────────────────────────────────────────
        self.post_btn = QPushButton("📤  Post")
        self.post_btn.setObjectName("primaryButton")
        self.post_btn.clicked.connect(self._on_post)
        layout.addWidget(self.post_btn)

        # ── Status ──────────────────────────────────────────────
        self.status_label = QLabel("Ready")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        layout.addWidget(self.status_label)

        return tab

    # ═══════════════════════════════════════════════════════════════
    # CONTENT LABELS
    # ═══════════════════════════════════════════════════════════════

    def _on_mature_changed(self):
        is_mature = self.mature_combo.currentData() == "adult"
        self.drug_cb.setEnabled(is_mature)
        self.violence_cb.setEnabled(is_mature)
        self.sexual_cb.setEnabled(is_mature)

    def _get_mature_sub_options(self) -> list:
        options = []
        if self.drug_cb.isChecked():
            options.append("drugs")
        if self.violence_cb.isChecked():
            options.append("violence")
        if self.sexual_cb.isChecked():
            options.append("sexual")
        return options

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
    # QUOTA DISPLAY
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

    def _update_quota_display(self):
        try:
            from .service import PublisherService
            blog = self._get_selected_blog()
            if not blog or blog.startswith("No "):
                self.ai_quota_label.setText("Quota: select a blog")
                self.ai_quota_label.setStyleSheet("color: #6c7086; font-size: 11px;")
                return
            
            service = PublisherService(blog_name=blog)
            used, limit, remaining = service.get_quota_status()
            service.close()
            
            seconds = self._get_seconds_until_quota_reset()
            hours = seconds // 3600
            mins = (seconds % 3600) // 60
            
            if remaining <= 0:
                self.ai_quota_label.setText(
                    f"⚠️ {used}/{limit} used — resets in {hours}h {mins:02d}m"
                )
                self.ai_quota_label.setStyleSheet("color: #f38ba8; font-size: 11px;")
            else:
                self.ai_quota_label.setText(
                    f"📊 {used}/{limit} used  •  {remaining} remaining  •  resets in {hours}h {mins:02d}m"
                )
                self.ai_quota_label.setStyleSheet("color: #a6adc8; font-size: 11px;")
        except Exception:
            self.ai_quota_label.setText("Quota: unavailable")
            self.ai_quota_label.setStyleSheet("color: #6c7086; font-size: 11px;")

    def _check_gemini_status(self):
        if self.cfg.has_gemini_key and self.cfg.ai_enabled:
            self.ai_status_label.setText("● Ready")
            self.ai_status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")
        else:
            self.ai_status_label.setText("● Not configured")
            self.ai_status_label.setStyleSheet("color: #f38ba8; font-size: 12px;")
        self._update_quota_display()

    # ═══════════════════════════════════════════════════════════════
    # MANUAL POST ACTION
    # ═══════════════════════════════════════════════════════════════

    def _on_post(self):
        blog = self._get_selected_blog()
        if not blog or blog.startswith("No "):
            QMessageBox.warning(
                self,
                "Missing Blog",
                "No blogs available. Check your API keys in Settings.",
            )
            return

        title = self.title_input.toPlainText().strip()
        body = self.body_input.toPlainText()
        tags = [
            t.strip()
            for t in self.tags_input.toPlainText().split(",")
            if t.strip()
        ]

        if not body.strip() and not title:
            QMessageBox.warning(
                self,
                "Empty Post",
                "Please enter a title or body content.",
            )
            return

        state = self.state_combo.currentData()
        mature_label = self.mature_combo.currentData()

        builder = NPFBuilder()

        if title:
            builder.add_text(title)

        media_files = {}

        for item in list(self._uploaded_media):
            marker = item["marker"].strip()
            if marker in body:
                body = body.replace(marker, "")

                ext = Path(item["file_path"]).suffix.lower()
                is_video = ext in (".mp4", ".webm", ".mov")

                mime_map = {
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".png": "image/png",
                    ".gif": "image/gif",
                    ".webp": "image/webp",
                    ".bmp": "image/bmp",
                    ".mp4": "video/mp4",
                    ".webm": "video/webm",
                    ".mov": "video/quicktime",
                }
                mime = mime_map.get(ext, "image/jpeg")

                builder.add_media(
                    identifier=item["identifier"],
                    mime_type=mime,
                    is_video=is_video,
                )

                media_files[item["identifier"]] = item["file_path"]

        body = body.strip()
        if body:
            builder.add_text(body)

        builder.set_tags(tags)
        builder.set_state(state)

        if mature_label == "adult":
            builder.set_mature_label("adult")

        self._set_running(True)
        self.status_label.setText("Posting...")
        self.status_label.setStyleSheet("color: #f9e2af; font-size: 12px;")

        self.worker = PublisherWorker(blog_name=blog)
        self.worker.set_npf_post(builder, media_files=media_files)
        self.worker.upload_complete.connect(self._on_post_done)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_post_done(self, count: int):
        self._set_running(False)
        if count > 0:
            self.status_label.setText("✅ Post published successfully")
            self.status_label.setStyleSheet("color: #a6e3a1; font-size: 12px;")
            self.title_input.clear()
            self.body_input.clear()
            self.tags_input.clear()
            self._uploaded_media = []
        else:
            self.status_label.setText("❌ Post failed")
            self.status_label.setStyleSheet("color: #f38ba8; font-size: 12px;")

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
        self.status_label.setText(f"Scheduled every {self.interval_spin.value()} minutes")
        self.status_label.setStyleSheet("color: #f9e2af; font-size: 12px;")

    def _stop_schedule(self):
        if self._schedule_timer:
            self._schedule_timer.stop()
            self._schedule_timer = None
        if hasattr(self, '_countdown_ticker') and self._countdown_ticker:
            self._countdown_ticker.stop()
        self._scheduled = False
        self.countdown_label.setVisible(False)
        self.status_label.setText("Ready")
        self.status_label.setStyleSheet("color: #a6adc8; font-size: 12px;")

    def _on_interval_changed(self, value: int):
        if self._scheduled:
            self._stop_schedule()
            self._start_schedule()

    def _scheduled_run(self):
        if self.worker and self.worker.isRunning():
            return
        # Scheduled posts go to queue
        self.state_combo.setCurrentIndex(0)  # Queue
        self._on_post()
        self._countdown_seconds = self.interval_spin.value() * 60
        self._update_countdown()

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
    # COMMON ACTIONS
    # ═══════════════════════════════════════════════════════════════

    def _on_stop(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.status_label.setText("⏸ Stopped")
            self.status_label.setStyleSheet("color: #f9e2af; font-size: 12px;")

    def _on_error(self, message: str):
        self._set_running(False)
        self.status_label.setText(f"❌ Error: {message[:50]}...")
        self.status_label.setStyleSheet("color: #f38ba8; font-size: 12px;")
        QMessageBox.critical(self, "Error", message)

    def _set_running(self, running: bool):
        self.post_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)

    def _on_ai_toggle(self, state):
        self.cfg.ai_enabled = bool(state)
        self.cfg.save()
        self._check_gemini_status()

    def showEvent(self, event):
        super().showEvent(event)
        self._load_blog_list()
        self._check_gemini_status()