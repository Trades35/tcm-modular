"""
Automator UI — queue manager, folder tagging, quota display, AI toggle.
"""

import logging
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QLineEdit,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QAbstractItemView,
    QVBoxLayout,
    QWidget,
)

from core.config import get_config
from core.paths import app_data_dir
from core.runtime import dev_mode_enabled
from modules.publisher.service import PublisherService
from .database import AutomatorDatabase
from .worker import UploadWorker

logger = logging.getLogger(__name__)


class AutomatorWidget(QWidget):
    """Automator tab — queue, uploads, AI toggle, quota awareness."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self.db = AutomatorDatabase(app_data_dir() / "automator_queue.db")
        self.worker = None
        self._setup_ui()
        self._load_blog_list()
        self._refresh_queue()
        self._update_quota_display()
        self._sync_ai_toggle()
        self._setup_scheduler()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        # ── Top Bar ─────────────────────────────────────────────
        top_bar = QWidget()
        top_bar.setStyleSheet("background-color: #181825; border-radius: 6px;")
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(12, 8, 12, 8)

        top_layout.addWidget(QLabel("📤 Upload to:"))
        self.blog_combo = QComboBox()
        self.blog_combo.setMinimumWidth(200)
        top_layout.addWidget(self.blog_combo)
        
        top_layout.addStretch()

        self.quota_label = QLabel("")
        self.quota_label.setStyleSheet("font-weight: bold;")
        top_layout.addWidget(self.quota_label)

        layout.addWidget(top_bar)

        # ── Splitter ─────────────────────────────────────────────
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: queue overview and item controls
        left = QVBoxLayout()
        queue_header = QHBoxLayout()
        queue_header.addWidget(QLabel("<b>📁 Upload Queue</b>"))
        self.queue_summary = QLabel("0 pending · 0 sent to Tumblr · 0 failed")
        self.queue_summary.setStyleSheet("color: #a6adc8; font-size: 11px;")
        queue_header.addStretch()
        queue_header.addWidget(self.queue_summary)
        left.addLayout(queue_header)

        self.queue_table = QTableWidget(0, 3)
        self.queue_table.setHorizontalHeaderLabels(["File", "Status", "Details"])
        self.queue_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.queue_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.queue_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.queue_table.itemSelectionChanged.connect(self._sync_queue_actions)
        self.queue_table.verticalHeader().setVisible(False)
        self.queue_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.queue_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.queue_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        left.addWidget(self.queue_table, stretch=1)

        btn_row = QHBoxLayout()
        self.add_btn = QPushButton("＋ Add Images")
        self.add_btn.clicked.connect(self._on_add_files)
        btn_row.addWidget(self.add_btn)

        self.scan_btn = QPushButton("Scan Folder…")
        self.scan_btn.setToolTip("Add supported images recursively. Each immediate subfolder name becomes a Tumblr tag.")
        self.scan_btn.clicked.connect(self._on_scan_folder)
        btn_row.addWidget(self.scan_btn)
        left.addLayout(btn_row)

        self.move_uploaded_cb = QCheckBox("Move successful uploads to an Uploaded subfolder")
        self.move_uploaded_cb.setChecked(True)
        self.move_uploaded_cb.setToolTip(
            "Applies to images added by Scan Folder. Failed uploads stay in the source folder."
        )
        left.addWidget(self.move_uploaded_cb)

        item_actions = QHBoxLayout()
        self.retry_btn = QPushButton("↻ Retry Failed")
        self.retry_btn.clicked.connect(self._on_retry_selected)
        item_actions.addWidget(self.retry_btn)

        self.edit_btn = QPushButton("Edit Caption / Tags…")
        self.edit_btn.clicked.connect(self._on_edit_selected)
        item_actions.addWidget(self.edit_btn)

        self.remove_btn = QPushButton("Remove Selected")
        self.remove_btn.clicked.connect(self._on_remove_selected)
        item_actions.addWidget(self.remove_btn)
        left.addLayout(item_actions)

        self.clear_btn = QPushButton("Clear Queue History…")
        self.clear_btn.clicked.connect(self._on_clear)
        left.addWidget(self.clear_btn)

        left_widget = QWidget()
        left_widget.setLayout(left)
        splitter.addWidget(left_widget)

        # Right: controls + log
        right = QVBoxLayout()

        # AI toggle group
        ai_group = QGroupBox("AI Captioning")
        ai_group.setStyleSheet("""
            QGroupBox {
                border: 1px solid #45475a;
                border-radius: 6px;
                margin-top: 8px;
                padding-top: 12px;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 4px;
                color: #cba6f7;
            }
        """)
        ai_layout = QHBoxLayout(ai_group)
        ai_layout.setContentsMargins(8, 4, 8, 8)

        self.ai_toggle = QCheckBox("Use AI captions for this batch")
        self.ai_toggle.setStyleSheet("font-weight: 500;")
        self.ai_toggle.toggled.connect(self._on_ai_toggled)
        ai_layout.addWidget(self.ai_toggle)

        ai_layout.addStretch()

        self.ai_status = QLabel("")
        self.ai_status.setStyleSheet("font-size: 11px;")
        ai_layout.addWidget(self.ai_status)

        right.addWidget(ai_group)

        schedule_group = QGroupBox("Scheduled Uploads")
        schedule_layout = QVBoxLayout(schedule_group)
        self.schedule_cb = QCheckBox("Send pending images to Tumblr's queue automatically while TCM is open")
        self.schedule_cb.toggled.connect(self._on_schedule_toggled)
        schedule_layout.addWidget(self.schedule_cb)
        interval_row = QHBoxLayout()
        interval_row.addWidget(QLabel("Every (minutes):"))
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(5, 1440)
        self.interval_spin.setValue(60)
        self.interval_spin.setEnabled(False)
        self.interval_spin.valueChanged.connect(self._on_interval_changed)
        interval_row.addWidget(self.interval_spin)
        interval_row.addStretch()
        schedule_layout.addLayout(interval_row)
        self.schedule_status = QLabel("Scheduled uploads are off.")
        self.schedule_status.setStyleSheet("color: #a6adc8; font-size: 11px;")
        schedule_layout.addWidget(self.schedule_status)
        right.addWidget(schedule_group)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFormat("Ready")
        self.progress_bar.setFixedHeight(24)
        right.addWidget(self.progress_bar)

        self.start_btn = QPushButton("▶ Start Upload")
        self.start_btn.setObjectName("primaryButton")
        self.start_btn.setMinimumHeight(36)
        self.start_btn.clicked.connect(self._on_start)
        right.addWidget(self.start_btn)

        self.stop_btn = QPushButton("⏹ Stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.setMinimumHeight(36)
        self.stop_btn.clicked.connect(self._on_stop)
        right.addWidget(self.stop_btn)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setStyleSheet("background-color: #11111b; border-radius: 6px;")
        right.addWidget(self.log, stretch=1)

        right_widget = QWidget()
        right_widget.setLayout(right)
        splitter.addWidget(right_widget)

        splitter.setSizes([400, 400])
        layout.addWidget(splitter, stretch=1)

    def _load_blog_list(self):
        self.blog_combo.clear()
        try:
            service = PublisherService(blog_name="")
            blogs = service.get_user_blogs()
            if not blogs:
                self.blog_combo.addItem("No blogs found")
                return
            for blog in blogs:
                name = blog["name"]
                title = blog.get("title", name)
                label = f"{title} ({name})" if title != name else name
                if blog.get("primary"):
                    label = f"★ {label}"
                self.blog_combo.addItem(label, name)
        except Exception:
            self.blog_combo.addItem("Error loading blogs")

    # ── AI toggle ─────────────────────────────────────────────────

    def _sync_ai_toggle(self):
        """Sync the per-batch toggle with the master config."""
        has_key = bool(self.cfg.get("ai_gemini_api_key", ""))
        enabled_in_config = bool(self.cfg.get("ai_enabled", False))
        quota = self.db.get_quota_status()
        has_quota = quota["remaining"] > 0

        self.ai_toggle.blockSignals(True)
        self.ai_toggle.setChecked(enabled_in_config and has_key and has_quota)
        self.ai_toggle.setEnabled(has_key and has_quota)
        self.ai_toggle.blockSignals(False)

        if not has_key:
            self.ai_status.setText("⚠ No Gemini key — add in Settings")
            self.ai_status.setStyleSheet("color: #f38ba8; font-size: 11px;")
        elif not enabled_in_config:
            self.ai_status.setText("Disabled in Settings")
            self.ai_status.setStyleSheet("color: #6c7086; font-size: 11px;")
        elif not has_quota:
            self.ai_status.setText("Quota exhausted")
            self.ai_status.setStyleSheet("color: #f38ba8; font-size: 11px;")
        else:
            self.ai_status.setText("✅ Ready")
            self.ai_status.setStyleSheet("color: #a6e3a1; font-size: 11px;")

    def _on_ai_toggled(self, checked: bool):
        """Per-batch toggle — does NOT change config, just overrides this run."""
        if not checked:
            self.ai_status.setText("Will skip captions")
            self.ai_status.setStyleSheet("color: #f9e2af; font-size: 11px;")

    # ── Queue actions ────────────────────────────────────────────

    def _on_add_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "Select Images", "", "Images (*.jpg *.jpeg *.png *.gif *.webp *.bmp)"
        )
        added = self.db.add_files([(str(Path(f).resolve()), "") for f in files])
        self._refresh_queue()
        if files:
            self._append_log("INFO", f"Added {added} new image(s); existing queue entries were skipped.")

    def _on_scan_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Scan Image Folder")
        if not folder:
            return
        supported = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
        discovered = []
        root = Path(folder)
        uploaded_dir = root / "Uploaded" if self.move_uploaded_cb.isChecked() else None
        try:
            for path in root.rglob("*"):
                if uploaded_dir and path.is_relative_to(uploaded_dir):
                    continue
                if not path.is_file() or path.suffix.lower() not in supported:
                    continue
                parent = path.parent.name if path.parent != root else ""
                discovered.append((str(path.resolve()), parent, str(uploaded_dir.resolve()) if uploaded_dir else ""))
        except OSError as exc:
            QMessageBox.warning(self, "Folder scan incomplete", f"Could not read the selected folder:\n{exc}")
        added = self.db.add_files(discovered)
        self._refresh_queue()
        move_note = f" Successful files will move to {uploaded_dir}." if uploaded_dir else ""
        self._append_log("INFO", f"Folder scan found {len(discovered)} image(s); added {added} new queue item(s).{move_note}")

    def _selected_file_ids(self) -> list[int]:
        rows = sorted({index.row() for index in self.queue_table.selectionModel().selectedRows()})
        return [self.queue_table.item(row, 0).data(Qt.ItemDataRole.UserRole) for row in rows]

    def _on_retry_selected(self):
        ids = self._selected_file_ids()
        if not ids:
            QMessageBox.information(self, "Select failed uploads", "Select one or more failed rows to retry.")
            return
        retried = sum(self.db.retry_file(file_id) for file_id in ids)
        self._refresh_queue()
        self._append_log("INFO", f"Returned {retried} failed item(s) to the pending queue.")

    def _on_edit_selected(self):
        ids = self._selected_file_ids()
        if len(ids) != 1:
            QMessageBox.information(self, "Select one queue item", "Select one image to edit its caption and tags.")
            return
        file_id = ids[0]
        item = next((row for row in self.db.get_all_files() if row["id"] == file_id), None)
        if not item:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Edit {item['filename']}")
        dialog.setMinimumWidth(420)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        caption_edit = QPlainTextEdit()
        caption_edit.setPlainText(item.get("caption", ""))
        caption_edit.setPlaceholderText("Optional caption. Leave blank to use AI captioning when enabled.")
        caption_edit.setMinimumHeight(100)
        tags_edit = QLineEdit(item.get("folder_tag", ""))
        tags_edit.setPlaceholderText("tag1, tag2")
        form.addRow("Caption:", caption_edit)
        form.addRow("Tags:", tags_edit)
        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.db.update_metadata(file_id, caption_edit.toPlainText().strip(), tags_edit.text().strip())
            self._refresh_queue()
            self._append_log("INFO", f"Updated caption and tags for {item['filename']}.")

    def _on_remove_selected(self):
        ids = self._selected_file_ids()
        if not ids:
            QMessageBox.information(self, "Select queue items", "Select one or more rows to remove.")
            return
        answer = QMessageBox.question(
            self,
            "Remove selected items?",
            f"Remove {len(ids)} selected item(s) from the local queue history? This does not delete the files.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        removed = sum(self.db.remove_file(file_id) for file_id in ids)
        self._refresh_queue()
        self._append_log("INFO", f"Removed {removed} queue item(s). Local files were left untouched.")

    def _on_clear(self):
        answer = QMessageBox.question(
            self,
            "Clear queue history?",
            "Remove all pending, uploaded, and failed entries from the local queue? Files on disk will not be deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.db.clear_queue()
        self._refresh_queue()
        self._append_log("INFO", "Queue history cleared. Files on disk were left untouched.")

    def _refresh_queue(self):
        files = self.db.get_all_files()
        self.queue_table.setRowCount(len(files))
        status_icons = {"pending": "⏳ Pending", "uploaded": "✓ Sent to Tumblr", "failed": "⚠ Failed"}
        for row, file in enumerate(files):
            file_item = QTableWidgetItem(file["filename"])
            file_item.setData(Qt.ItemDataRole.UserRole, file["id"])
            file_item.setToolTip(file["filepath"])
            status_item = QTableWidgetItem(status_icons.get(file["status"], file["status"].title()))
            details = file.get("error_msg") or file.get("caption") or file.get("folder_tag", "")
            details_item = QTableWidgetItem(details)
            if details:
                details_item.setToolTip(details)
            if file["status"] == "failed":
                status_item.setForeground(QColor("#f38ba8"))
            elif file["status"] == "uploaded":
                status_item.setForeground(QColor("#a6e3a1"))
            self.queue_table.setItem(row, 0, file_item)
            self.queue_table.setItem(row, 1, status_item)
            self.queue_table.setItem(row, 2, details_item)
        status = self.db.get_queue_status()
        self.queue_summary.setText(
            f"{status['pending']} pending · {status['uploaded']} sent to Tumblr · {status['failed']} failed"
        )
        self._sync_queue_actions()
        self._set_queue_controls_enabled(not (self.worker and self.worker.isRunning()))

    def _sync_queue_actions(self):
        selected_rows = self.queue_table.selectionModel().selectedRows()
        ids = [self.queue_table.item(index.row(), 0).data(Qt.ItemDataRole.UserRole) for index in selected_rows]
        files_by_id = {item["id"]: item for item in self.db.get_all_files()}
        enabled = not (self.worker and self.worker.isRunning())
        self.remove_btn.setEnabled(bool(ids) and enabled)
        selected_statuses = [files_by_id.get(file_id, {}).get("status") for file_id in ids]
        self.edit_btn.setEnabled(len(ids) == 1 and selected_statuses[0] in {"pending", "failed"} and enabled)
        self.retry_btn.setEnabled(
            enabled and any(files_by_id.get(file_id, {}).get("status") == "failed" for file_id in ids)
        )

    def _update_quota_display(self):
        q = self.db.get_quota_status()
        self.quota_label.setText(f"🤖 Gemini: {q['remaining']}/{q['limit']} left today")
        if q["remaining"] == 0:
            self.quota_label.setStyleSheet("color: #f38ba8; font-weight: bold;")
        else:
            self.quota_label.setStyleSheet("color: #a6e3a1; font-weight: bold;")
        self._sync_ai_toggle()

    # ── Scheduling and upload ────────────────────────────────────

    def _setup_scheduler(self):
        self.schedule_timer = QTimer(self)
        self.schedule_timer.timeout.connect(self._run_scheduled_upload)
        if dev_mode_enabled():
            self.schedule_cb.setEnabled(False)
            self.schedule_cb.setToolTip("Scheduled live uploads are disabled in Developer mode.")
            self.schedule_status.setText("Unavailable in Developer mode.")

    def _on_schedule_toggled(self, enabled: bool):
        if enabled and not dev_mode_enabled():
            self.interval_spin.setEnabled(True)
            self.schedule_timer.start(self.interval_spin.value() * 60 * 1000)
            self.schedule_status.setText(
                f"On · sends pending images to Tumblr every {self.interval_spin.value()} minutes while TCM is open."
            )
        else:
            self.schedule_timer.stop()
            self.interval_spin.setEnabled(False)
            if not dev_mode_enabled():
                self.schedule_status.setText("Scheduled uploads are off.")

    def _on_interval_changed(self, minutes: int):
        if self.schedule_cb.isChecked() and not dev_mode_enabled():
            self.schedule_timer.start(minutes * 60 * 1000)
            self.schedule_status.setText(
                f"On · sends pending images to Tumblr every {minutes} minutes while TCM is open."
            )

    def _run_scheduled_upload(self):
        if self.worker and self.worker.isRunning():
            self._append_log("INFO", "Scheduled run skipped because an upload is already active.")
            return
        if not self.db.get_pending_files():
            self._append_log("INFO", "Scheduled run checked the queue; there are no pending images.")
            return
        self._append_log("INFO", "Scheduled upload started.")
        self._start_upload(scheduled=True)

    def _set_queue_controls_enabled(self, enabled: bool):
        for control in (
            self.queue_table, self.add_btn, self.scan_btn, self.retry_btn,
            self.edit_btn, self.remove_btn, self.clear_btn,
        ):
            control.setEnabled(enabled)

    def _on_start(self, *_args):
        self._start_upload(scheduled=False)

    def _start_upload(self, scheduled: bool):
        blog = self.blog_combo.currentData()
        if not blog:
            if not scheduled:
                QMessageBox.warning(self, "Missing Blog", "Select a blog first.")
            else:
                self._append_log("ERROR", "Scheduled upload skipped: no target blog is selected.")
            return
        if not self.db.get_pending_files():
            if not scheduled:
                QMessageBox.information(self, "Queue is empty", "Add or scan for images before starting an upload.")
            return
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._set_queue_controls_enabled(False)
        self.progress_bar.setValue(0)
        if not scheduled:
            self.log.clear()

        use_ai = self.ai_toggle.isChecked()

        self.worker = UploadWorker(blog, self.db, use_ai=use_ai)
        self.worker.log_message.connect(self._append_log)
        self.worker.progress.connect(self._on_progress)
        self.worker.quota_updated.connect(lambda _: self._update_quota_display())
        self.worker.finished.connect(self._on_finished)
        self.worker.error_occurred.connect(lambda e: self._append_log("ERROR", e))
        self.worker.start()

    def _on_stop(self):
        if self.worker:
            self.worker.stop()
            self._append_log("INFO", "Stopping...")

    def _append_log(self, level: str, msg: str):
        self.log.appendPlainText(f"[{level}] {msg}")

    def _on_progress(self, current: int, total: int):
        self.progress_bar.setMaximum(total)
        self.progress_bar.setValue(current)
        self.progress_bar.setFormat(f"{current}/{total}")

    def _on_finished(self):
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self._set_queue_controls_enabled(True)
        self._refresh_queue()
        self._update_quota_display()
        self.progress_bar.setFormat("Complete")

    def showEvent(self, event):
        """Refresh quota and AI state when the tab becomes visible."""
        super().showEvent(event)
        self._update_quota_display()
