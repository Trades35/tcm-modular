"""
Settings UI — API keys, AI configuration panel.
Two-column layout: Tumblr + Gemini side-by-side, then AI settings below.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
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
from .service import SettingsService
from .worker import SettingsWorker


class SettingsWidget(QWidget):
    """Settings tab for API keys and AI configuration."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self.worker = None
        self._setup_ui()
        self._load_current_settings()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background-color: transparent; }")

        container = QWidget()
        container.setStyleSheet("background-color: transparent;")
        container_layout = QVBoxLayout(container)
        container_layout.setSpacing(16)
        container_layout.setContentsMargins(0, 0, 0, 0)

        top_row = QHBoxLayout()
        top_row.setSpacing(16)

        tumblr_group = self._build_tumblr_group()
        top_row.addWidget(tumblr_group, stretch=1)

        gemini_group = self._build_gemini_group()
        top_row.addWidget(gemini_group, stretch=1)

        container_layout.addLayout(top_row)

        ai_group = self._build_ai_group()
        container_layout.addWidget(ai_group)

        save_row = QHBoxLayout()
        save_row.addStretch()
        self.save_all_btn = QPushButton("💾 Save All Settings")
        self.save_all_btn.setObjectName("primaryButton")
        self.save_all_btn.setMinimumWidth(200)
        self.save_all_btn.setMinimumHeight(40)
        self.save_all_btn.clicked.connect(self._on_save_all)
        save_row.addWidget(self.save_all_btn)
        save_row.addStretch()
        container_layout.addLayout(save_row)

        container_layout.addStretch()
        scroll.setWidget(container)
        layout.addWidget(scroll)

    def _build_tumblr_group(self) -> QGroupBox:
        group = QGroupBox("🔑 Tumblr API (OAuth 1.0a)")
        layout = QFormLayout(group)
        layout.setSpacing(8)
        layout.setContentsMargins(16, 20, 16, 16)

        self.consumer_key_input = QLineEdit()
        self.consumer_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addRow("Consumer Key:", self._build_key_row(self.consumer_key_input))

        self.consumer_secret_input = QLineEdit()
        self.consumer_secret_input.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addRow("Consumer Secret:", self._build_key_row(self.consumer_secret_input))

        self.oauth_token_input = QLineEdit()
        self.oauth_token_input.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addRow("OAuth Token:", self._build_key_row(self.oauth_token_input))

        self.oauth_secret_input = QLineEdit()
        self.oauth_secret_input.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addRow("OAuth Secret:", self._build_key_row(self.oauth_secret_input))

        actions = QHBoxLayout()
        self.tumblr_test_btn = QPushButton("🔌 Test Connection")
        self.tumblr_test_btn.clicked.connect(self._on_test_tumblr)
        actions.addWidget(self.tumblr_test_btn)

        self.tumblr_status = QLabel("")
        self.tumblr_status.setStyleSheet("font-size: 12px;")
        actions.addWidget(self.tumblr_status, stretch=1)
        layout.addRow("", actions)

        return group

    def _build_gemini_group(self) -> QGroupBox:
        group = QGroupBox("🤖 Google Gemini (AI Captions)")
        layout = QFormLayout(group)
        layout.setSpacing(8)
        layout.setContentsMargins(16, 20, 16, 16)

        self.gemini_key_input = QLineEdit()
        self.gemini_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addRow("API Key:", self._build_key_row(self.gemini_key_input))

        actions = QHBoxLayout()
        self.gemini_test_btn = QPushButton("🔌 Test Connection")
        self.gemini_test_btn.clicked.connect(self._on_test_gemini)
        actions.addWidget(self.gemini_test_btn)

        self.gemini_status = QLabel("")
        self.gemini_status.setStyleSheet("font-size: 12px;")
        actions.addWidget(self.gemini_status, stretch=1)
        layout.addRow("", actions)

        return group

    def _build_ai_group(self) -> QGroupBox:
        group = QGroupBox("🧠 AI Caption Settings")
        layout = QVBoxLayout(group)
        layout.setSpacing(10)
        layout.setContentsMargins(16, 20, 16, 16)

        self.ai_enabled_cb = QCheckBox("Enable AI-generated captions for uploads")
        self.ai_enabled_cb.setStyleSheet("font-weight: 500;")
        layout.addWidget(self.ai_enabled_cb)

        model_row = QHBoxLayout()
        model_row.addWidget(QLabel("Model:"))
        self.model_combo = QComboBox()
        self.model_combo.addItems([
            "gemini-2.5-flash",
            "gemini-2.5-flash-lite",
            "gemini-2.5-pro",
            "gemini-3.8-flash",
            "gemini-3.7-flash",
            "gemini-3.5-flash",
        ])
        self.model_combo.setMinimumWidth(200)
        model_row.addWidget(self.model_combo)
        model_row.addStretch()
        layout.addLayout(model_row)

        layout.addWidget(QLabel("Caption Prompt Template:"))
        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setPlaceholderText(
            "Describe this image in a single engaging sentence. "
            "Keep it under 200 characters. No hashtags."
        )
        self.prompt_edit.setMaximumHeight(80)
        layout.addWidget(self.prompt_edit)

        return group

    def _build_key_row(self, input_widget: QLineEdit) -> QWidget:
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(4)

        input_widget.setMinimumWidth(250)
        row_layout.addWidget(input_widget)

        toggle_btn = QPushButton("👁")
        toggle_btn.setFixedWidth(32)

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

    def _load_current_settings(self):
        self.consumer_key_input.setText(self.cfg.get("tumblr_consumer_key", ""))
        self.consumer_secret_input.setText(self.cfg.get("tumblr_consumer_secret", ""))
        self.oauth_token_input.setText(self.cfg.get("tumblr_oauth_token", ""))
        self.oauth_secret_input.setText(self.cfg.get("tumblr_oauth_secret", ""))
        self.gemini_key_input.setText(self.cfg.get("ai_gemini_api_key", ""))
        self.ai_enabled_cb.setChecked(bool(self.cfg.get("ai_enabled", False)))
        
        model = self.cfg.get("ai_model", "gemini-2.0-flash")
        idx = self.model_combo.findText(model)
        if idx >= 0:
            self.model_combo.setCurrentIndex(idx)
        else:
            self.model_combo.addItem(model)
            self.model_combo.setCurrentText(model)

        self.prompt_edit.setPlainText(self.cfg.get("ai_prompt", ""))

    def _on_save_all(self):
        SettingsService.save_tumblr_keys(
            self.consumer_key_input.text().strip(),
            self.consumer_secret_input.text().strip(),
            self.oauth_token_input.text().strip(),
            self.oauth_secret_input.text().strip(),
        )

        SettingsService.save_gemini_key(self.gemini_key_input.text().strip())

        SettingsService.save_ai_settings(
            self.ai_enabled_cb.isChecked(),
            self.model_combo.currentText(),
            self.prompt_edit.toPlainText().strip(),
        )

        QMessageBox.information(self, "Settings Saved", "All settings have been saved to config.json.")

    def _on_test_tumblr(self):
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
        self.tumblr_test_btn.setEnabled(True)
        if success:
            self.tumblr_status.setText(f"✅ {message}")
            self.tumblr_status.setStyleSheet("color: #a6e3a1; font-size: 12px;")
        else:
            self.tumblr_status.setText(f"❌ {message}")
            self.tumblr_status.setStyleSheet("color: #f38ba8; font-size: 12px;")

    def _on_gemini_result(self, service_name: str, success: bool, message: str):
        self.gemini_test_btn.setEnabled(True)
        if success:
            self.gemini_status.setText(f"✅ {message}")
            self.gemini_status.setStyleSheet("color: #a6e3a1; font-size: 12px;")
        else:
            self.gemini_status.setText(f"❌ {message}")
            self.gemini_status.setStyleSheet("color: #f38ba8; font-size: 12px;")

    def _on_worker_error(self, message: str):
        self.tumblr_test_btn.setEnabled(True)
        self.gemini_test_btn.setEnabled(True)
        QMessageBox.critical(self, "Error", f"An error occurred:\n\n{message}")

    def showEvent(self, event):
        super().showEvent(event)
        self._load_current_settings()