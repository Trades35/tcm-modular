"""
Settings UI — API keys, paths, AI configuration panel.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.config import get_config
from core.events import emit
from .service import SettingsService
from .worker import SettingsWorker


class SettingsWidget(QWidget):
    """Settings tab for API keys, paths, and AI configuration."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self.worker = None
        self._setup_ui()
        self._load_current_settings()

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Scrollable container
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; }")

        container = QWidget()
        container.setMaximumWidth(600)
        container_layout = QVBoxLayout(container)
        container_layout.setSpacing(12)
        container_layout.setContentsMargins(12, 12, 12, 12)

        # ── Tumblr API Section ──────────────────────────────────
        tumblr_group = QGroupBox("Tumblr API (OAuth 1.0a)")
        tumblr_layout = QFormLayout(tumblr_group)
        tumblr_layout.setSpacing(6)

        # Consumer Key
        self.consumer_key_input = QLineEdit()
        self.consumer_key_input.setPlaceholderText("Consumer Key from api.tumblr.com")
        self.consumer_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        tumblr_layout.addRow("Consumer Key:", self._build_key_row(self.consumer_key_input))

        # Consumer Secret
        self.consumer_secret_input = QLineEdit()
        self.consumer_secret_input.setPlaceholderText("Consumer Secret")
        self.consumer_secret_input.setEchoMode(QLineEdit.EchoMode.Password)
        tumblr_layout.addRow("Consumer Secret:", self._build_key_row(self.consumer_secret_input))

        # OAuth Token
        self.oauth_token_input = QLineEdit()
        self.oauth_token_input.setPlaceholderText("OAuth Token")
        self.oauth_token_input.setEchoMode(QLineEdit.EchoMode.Password)
        tumblr_layout.addRow("OAuth Token:", self._build_key_row(self.oauth_token_input))

        # OAuth Secret
        self.oauth_secret_input = QLineEdit()
        self.oauth_secret_input.setPlaceholderText("OAuth Secret")
        self.oauth_secret_input.setEchoMode(QLineEdit.EchoMode.Password)
        tumblr_layout.addRow("OAuth Secret:", self._build_key_row(self.oauth_secret_input))

        # Test + Save buttons
        tumblr_actions = QHBoxLayout()
        self.tumblr_test_btn = QPushButton("🔌 Test Connection")
        self.tumblr_test_btn.clicked.connect(self._on_test_tumblr)
        tumblr_actions.addWidget(self.tumblr_test_btn)

        self.tumblr_status = QLabel("")
        self.tumblr_status.setStyleSheet("font-size: 12px;")
        tumblr_actions.addWidget(self.tumblr_status, stretch=1)
        tumblr_layout.addRow("", tumblr_actions)

        container_layout.addWidget(tumblr_group)

        # ── Google Gemini Section ───────────────────────────────
        gemini_group = QGroupBox("Google Gemini (AI Captions)")
        gemini_layout = QFormLayout(gemini_group)
        gemini_layout.setSpacing(6)

        self.gemini_key_input = QLineEdit()
        self.gemini_key_input.setPlaceholderText("API Key from aistudio.google.com")
        self.gemini_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        gemini_layout.addRow("API Key:", self._build_key_row(self.gemini_key_input))

        gemini_actions = QHBoxLayout()
        self.gemini_test_btn = QPushButton("🔌 Test Connection")
        self.gemini_test_btn.clicked.connect(self._on_test_gemini)
        gemini_actions.addWidget(self.gemini_test_btn)

        self.gemini_status = QLabel("")
        self.gemini_status.setStyleSheet("font-size: 12px;")
        gemini_actions.addWidget(self.gemini_status, stretch=1)
        gemini_layout.addRow("", gemini_actions)

        container_layout.addWidget(gemini_group)

        # ── Paths Section ───────────────────────────────────────
        paths_group = QGroupBox("Folder Paths")
        paths_layout = QFormLayout(paths_group)
        paths_layout.setSpacing(6)

        # Queue folder
        queue_row = QHBoxLayout()
        self.queue_path_input = QLineEdit()
        self.queue_path_input.setPlaceholderText("Queue folder for uploads...")
        queue_row.addWidget(self.queue_path_input)
        queue_browse_btn = QPushButton("...")
        queue_browse_btn.setFixedWidth(40)
        queue_browse_btn.clicked.connect(self._browse_queue)
        queue_row.addWidget(queue_browse_btn)
        paths_layout.addRow("Queue Folder:", queue_row)

        # Uploaded folder
        uploaded_row = QHBoxLayout()
        self.uploaded_path_input = QLineEdit()
        self.uploaded_path_input.setPlaceholderText("Uploaded folder (completed)...")
        uploaded_row.addWidget(self.uploaded_path_input)
        uploaded_browse_btn = QPushButton("...")
        uploaded_browse_btn.setFixedWidth(40)
        uploaded_browse_btn.clicked.connect(self._browse_uploaded)
        uploaded_row.addWidget(uploaded_browse_btn)
        paths_layout.addRow("Uploaded Folder:", uploaded_row)

        container_layout.addWidget(paths_group)

        # ── AI Caption Settings ─────────────────────────────────
        ai_group = QGroupBox("AI Caption Settings")
        ai_layout = QVBoxLayout(ai_group)
        ai_layout.setSpacing(8)

        self.ai_enabled_cb = QCheckBox("Enable AI-generated captions for uploads")
        ai_layout.addWidget(self.ai_enabled_cb)

        model_layout = QHBoxLayout()
        model_layout.addWidget(QLabel("Model:"))
        self.model_combo = QComboBox()
        self.model_combo.addItems([
            "gemini-2.0-flash",
            "gemini-1.5-flash",
            "gemini-1.5-pro",
        ])
        self.model_combo.setMinimumWidth(200)
        model_layout.addWidget(self.model_combo)
        model_layout.addStretch()
        ai_layout.addLayout(model_layout)

        ai_layout.addWidget(QLabel("Caption Prompt Template:"))
        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setPlaceholderText(
            "Describe this image in a single engaging sentence. "
            "Keep it under 200 characters. No hashtags."
        )
        self.prompt_edit.setMaximumHeight(80)
        ai_layout.addWidget(self.prompt_edit)

        container_layout.addWidget(ai_group)

        # ── Save All Button ─────────────────────────────────────
        save_row = QHBoxLayout()
        save_row.addStretch()
        self.save_all_btn = QPushButton("💾 Save All Settings")
        self.save_all_btn.setObjectName("primaryButton")
        self.save_all_btn.setMinimumWidth(200)
        self.save_all_btn.clicked.connect(self._on_save_all)
        save_row.addWidget(self.save_all_btn)
        save_row.addStretch()
        container_layout.addLayout(save_row)

        container_layout.addStretch()
        scroll.setWidget(container)
        layout.addWidget(scroll)

    def _build_key_row(self, input_widget: QLineEdit) -> QWidget:
        """Build a row with a show/hide toggle for password fields."""
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(4)

        input_widget.setMinimumWidth(350)
        row_layout.addWidget(input_widget)

        toggle_btn = QPushButton("👁")
        toggle_btn.setFixedWidth(36)
        toggle_btn.setToolTip("Show/Hide")

        def toggle():
            if input_widget.echoMode() == QLineEdit.EchoMode.Password:
                input_widget.setEchoMode(QLineEdit.EchoMode.Normal)
                toggle_btn.setText("🙈")
            else:
                input_widget.setEchoMode(QLineEdit.EchoMode.Password)
                toggle_btn.setText("👁")

        toggle_btn.clicked.connect(toggle)
        row_layout.addWidget(toggle_btn)
        return row

    def _browse_queue(self):
        """Browse for queue folder."""
        directory = QFileDialog.getExistingDirectory(
            self, "Select Queue Folder", self.queue_path_input.text() or "."
        )
        if directory:
            self.queue_path_input.setText(directory)

    def _browse_uploaded(self):
        """Browse for uploaded folder."""
        directory = QFileDialog.getExistingDirectory(
            self, "Select Uploaded Folder", self.uploaded_path_input.text() or "."
        )
        if directory:
            self.uploaded_path_input.setText(directory)

    # ═══════════════════════════════════════════════════════════════
    # LOAD / SAVE
    # ═══════════════════════════════════════════════════════════════

    def _load_current_settings(self):
        """Populate fields from current config."""
        self.consumer_key_input.setText(self.cfg.tumblr_consumer_key)
        self.consumer_secret_input.setText(self.cfg.tumblr_consumer_secret)
        self.oauth_token_input.setText(self.cfg.tumblr_oauth_token)
        self.oauth_secret_input.setText(self.cfg.tumblr_oauth_secret)

        self.gemini_key_input.setText(self.cfg.ai_gemini_api_key)

        pub = self.cfg.publisher_settings
        self.queue_path_input.setText(pub.get("queue_dir", "queue"))
        self.uploaded_path_input.setText(pub.get("uploaded_dir", "uploaded"))

        self.ai_enabled_cb.setChecked(self.cfg.ai_enabled)
        idx = self.model_combo.findText(self.cfg.ai_model)
        if idx >= 0:
            self.model_combo.setCurrentIndex(idx)
        self.prompt_edit.setPlainText(self.cfg.ai_prompt)

    def _on_save_all(self):
        """Save all settings."""
        SettingsService.save_tumblr_keys(
            self.consumer_key_input.text().strip(),
            self.consumer_secret_input.text().strip(),
            self.oauth_token_input.text().strip(),
            self.oauth_secret_input.text().strip(),
        )

        SettingsService.save_gemini_key(self.gemini_key_input.text().strip())

        SettingsService.save_paths(
            self.queue_path_input.text().strip() or "queue",
            self.uploaded_path_input.text().strip() or "uploaded",
        )

        SettingsService.save_ai_settings(
            self.ai_enabled_cb.isChecked(),
            self.model_combo.currentText(),
            self.prompt_edit.toPlainText().strip(),
        )

        emit("settings.updated", {})

        QMessageBox.information(self, "Settings Saved", "All settings have been saved.")

    # ═══════════════════════════════════════════════════════════════
    # VALIDATION
    # ═══════════════════════════════════════════════════════════════

    def _on_test_tumblr(self):
        """Test Tumblr API credentials."""
        consumer_key = self.consumer_key_input.text().strip()
        consumer_secret = self.consumer_secret_input.text().strip()
        oauth_token = self.oauth_token_input.text().strip()
        oauth_secret = self.oauth_secret_input.text().strip()

        if not all([consumer_key, consumer_secret, oauth_token, oauth_secret]):
            QMessageBox.warning(self, "Missing Keys", "Please fill in all four Tumblr API fields.")
            return

        self.tumblr_test_btn.setEnabled(False)
        self.tumblr_status.setText("Testing...")
        self.tumblr_status.setStyleSheet("color: #f9e2af; font-size: 12px;")

        self.worker = SettingsWorker()
        self.worker.set_tumblr_test(consumer_key, consumer_secret, oauth_token, oauth_secret)
        self.worker.validation_complete.connect(self._on_tumblr_result)
        self.worker.error_occurred.connect(self._on_worker_error)
        self.worker.start()

    def _on_test_gemini(self):
        """Test Google Gemini API key."""
        api_key = self.gemini_key_input.text().strip()

        if not api_key:
            QMessageBox.warning(self, "Missing Key", "Please enter a Gemini API key.")
            return

        self.gemini_test_btn.setEnabled(False)
        self.gemini_status.setText("Testing...")
        self.gemini_status.setStyleSheet("color: #f9e2af; font-size: 12px;")

        self.worker = SettingsWorker()
        self.worker.set_gemini_test(api_key)
        self.worker.validation_complete.connect(self._on_gemini_result)
        self.worker.error_occurred.connect(self._on_worker_error)
        self.worker.start()

    def _on_tumblr_result(self, service_name: str, success: bool, message: str):
        """Handle Tumblr validation result."""
        self.tumblr_test_btn.setEnabled(True)
        if success:
            self.tumblr_status.setText(f"✅ {message}")
            self.tumblr_status.setStyleSheet("color: #a6e3a1; font-size: 12px;")
        else:
            self.tumblr_status.setText(f"❌ {message}")
            self.tumblr_status.setStyleSheet("color: #f38ba8; font-size: 12px;")

    def _on_gemini_result(self, service_name: str, success: bool, message: str):
        """Handle Gemini validation result."""
        self.gemini_test_btn.setEnabled(True)
        if success:
            self.gemini_status.setText(f"✅ {message}")
            self.gemini_status.setStyleSheet("color: #a6e3a1; font-size: 12px;")
        else:
            self.gemini_status.setText(f"❌ {message}")
            self.gemini_status.setStyleSheet("color: #f38ba8; font-size: 12px;")

    def _on_worker_error(self, message: str):
        """Handle worker errors."""
        self.tumblr_test_btn.setEnabled(True)
        self.gemini_test_btn.setEnabled(True)
        QMessageBox.critical(self, "Error", f"An error occurred:\n\n{message}")

    def showEvent(self, event):
        """Reload settings when tab becomes visible."""
        super().showEvent(event)
        self._load_current_settings()