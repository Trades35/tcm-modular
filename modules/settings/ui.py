"""
Settings UI — GUI panel for API keys, paths, and AI configuration.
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
from .service import validate_tumblr_keys


class SettingsWidget(QWidget):
    """Settings panel for API keys, paths, and AI configuration."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = get_config()
        self._setup_ui()
        self._load_settings()

    def _setup_ui(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background-color: #1e1e2e; }")

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setSpacing(16)
        layout.setContentsMargins(16, 16, 16, 16)

        # ── Tumblr API Keys ──────────────────────────────────────
        api_group = QGroupBox("Tumblr API Keys")
        api_layout = QVBoxLayout(api_group)

        api_desc = QLabel(
            "API keys for uploading images and downloading posts.\n"
            "Get yours at: https://www.tumblr.com/oauth/apps"
        )
        api_desc.setWordWrap(True)
        api_desc.setStyleSheet("color: #a6adc8; font-size: 12px;")
        api_layout.addWidget(api_desc)

        api_form = QFormLayout()

        self.consumer_key = self._make_api_field("Consumer Key:")
        api_form.addRow("Consumer Key:", self.consumer_key)

        self.consumer_secret = self._make_api_field("Consumer Secret:")
        api_form.addRow("Consumer Secret:", self.consumer_secret)

        self.oauth_token = self._make_api_field("OAuth Token:")
        api_form.addRow("OAuth Token:", self.oauth_token)

        self.oauth_secret = self._make_api_field("OAuth Secret:")
        api_form.addRow("OAuth Secret:", self.oauth_secret)

        # Test Connection button
        test_layout = QHBoxLayout()
        self.test_btn = QPushButton("🔌 Test Connection")
        self.test_btn.clicked.connect(self._test_connection)
        test_layout.addWidget(self.test_btn)

        self.test_status = QLabel("")
        self.test_status.setStyleSheet("font-size: 12px;")
        test_layout.addWidget(self.test_status)
        test_layout.addStretch()
        api_layout.addLayout(test_layout)

        api_layout.addLayout(api_form)
        layout.addWidget(api_group)

        # ── Default Paths ────────────────────────────────────────
        pub_group = QGroupBox("Default Paths")
        pub_layout = QFormLayout(pub_group)

        self.queue_dir = self._make_path_field("Queue folder:", "Select Queue Folder")
        pub_layout.addRow("Queue folder:", self.queue_dir)

        self.uploaded_dir = self._make_path_field("Uploaded folder:", "Select Uploaded Folder")
        pub_layout.addRow("Uploaded folder:", self.uploaded_dir)

        layout.addWidget(pub_group)

        # ── AI Captions ──────────────────────────────────────────
        ai_group = QGroupBox("AI Captions (Google Gemini)")
        ai_layout = QVBoxLayout(ai_group)

        self.ai_enabled = QCheckBox("Enable AI-generated captions")
        self.ai_enabled.setToolTip("Requires a free API key from https://aistudio.google.com/apikey")
        ai_layout.addWidget(self.ai_enabled)

        ai_form = QFormLayout()

        self.ai_api_key = self._make_api_field("Gemini API Key:")
        ai_form.addRow("Gemini API Key:", self.ai_api_key)

        self.ai_model = QComboBox()
        self.ai_model.addItem("Gemini 2.5 Flash (fast, free tier)", "gemini-2.5-flash")
        self.ai_model.addItem("Gemini 2.0 Flash (legacy)", "gemini-2.0-flash")
        ai_form.addRow("Model:", self.ai_model)

        ai_layout.addLayout(ai_form)

        prompt_label = QLabel("Prompt template:")
        prompt_label.setStyleSheet("margin-top: 6px;")
        ai_layout.addWidget(prompt_label)

        self.ai_prompt = QPlainTextEdit()
        self.ai_prompt.setPlaceholderText(
            "Write a short, casual caption for this image. "
            "Keep it under 200 characters. No hashtags."
        )
        self.ai_prompt.setMaximumHeight(80)
        ai_layout.addWidget(self.ai_prompt)

        layout.addWidget(ai_group)

        # ── Save Button ──────────────────────────────────────────
        save_btn = QPushButton("💾 Save Settings")
        save_btn.setObjectName("primaryButton")
        save_btn.clicked.connect(self._save_settings)
        layout.addWidget(save_btn)

        layout.addStretch()
        scroll.setWidget(container)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    def _make_api_field(self, placeholder):
        """Create a QLineEdit with a show/hide toggle button."""
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        line_edit = QLineEdit()
        line_edit.setEchoMode(QLineEdit.Password)
        line_edit.setPlaceholderText("Enter key...")
        layout.addWidget(line_edit)

        toggle_btn = QPushButton("👁")
        toggle_btn.setFixedWidth(36)
        toggle_btn.setToolTip("Show/hide key")
        toggle_btn.setCheckable(True)
        toggle_btn.toggled.connect(
            lambda checked, le=line_edit: le.setEchoMode(
                QLineEdit.Normal if checked else QLineEdit.Password
            )
        )
        layout.addWidget(toggle_btn)

        return widget

    def _make_path_field(self, placeholder, dialog_title):
        """Create a QLineEdit with a browse button."""
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        line_edit = QLineEdit()
        line_edit.setPlaceholderText(placeholder)
        layout.addWidget(line_edit)

        browse_btn = QPushButton("...")
        browse_btn.setFixedWidth(40)
        browse_btn.clicked.connect(
            lambda: self._browse_folder(line_edit, dialog_title)
        )
        layout.addWidget(browse_btn)

        return widget

    def _browse_folder(self, line_edit, title):
        directory = QFileDialog.getExistingDirectory(self, title, line_edit.text() or ".")
        if directory:
            line_edit.setText(directory)

    # ── Helpers ──────────────────────────────────────────────────

    def _get_api_value(self, widget):
        return widget.findChild(QLineEdit).text().strip()

    def _set_api_value(self, widget, value):
        widget.findChild(QLineEdit).setText(value)

    def _get_path_value(self, widget):
        return widget.findChild(QLineEdit).text().strip()

    def _set_path_value(self, widget, value):
        widget.findChild(QLineEdit).setText(value)

    # ── Test Connection ─────────────────────────────────────────

    def _test_connection(self):
        """Test Tumblr API connection with current keys."""
        result = validate_tumblr_keys(
            self._get_api_value(self.consumer_key),
            self._get_api_value(self.consumer_secret),
            self._get_api_value(self.oauth_token),
            self._get_api_value(self.oauth_secret),
        )

        if result is None:
            self.test_status.setText("✅ Connected")
            self.test_status.setStyleSheet("color: #a6e3a1; font-size: 12px;")
        else:
            self.test_status.setText(f"❌ {result}")
            self.test_status.setStyleSheet("color: #f38ba8; font-size: 12px;")

    # ── Load / Save ─────────────────────────────────────────────

    def _load_settings(self):
        """Populate UI from Config."""
        pub = self.cfg.publisher_settings
        self._set_api_value(self.consumer_key, pub.get("consumer_key", ""))
        self._set_api_value(self.consumer_secret, pub.get("consumer_secret", ""))
        self._set_api_value(self.oauth_token, pub.get("oauth_token", ""))
        self._set_api_value(self.oauth_secret, pub.get("oauth_secret", ""))
        self._set_path_value(self.queue_dir, pub.get("queue_dir", "queue"))
        self._set_path_value(self.uploaded_dir, pub.get("uploaded_dir", "uploaded"))

        ai = pub.get("ai_captions", {})
        self.ai_enabled.setChecked(ai.get("enabled", False))
        self._set_api_value(self.ai_api_key, ai.get("gemini_api_key", ""))

        model = ai.get("model", "gemini-2.5-flash")
        for i in range(self.ai_model.count()):
            if self.ai_model.itemData(i) == model:
                self.ai_model.setCurrentIndex(i)
                break

        self.ai_prompt.setPlainText(
            ai.get("prompt", "Write a short, casual caption for this image. Keep it under 200 characters. No hashtags.")
        )

    def _save_settings(self):
        """Save settings to Config and emit event."""
        self.cfg.publisher_settings = {
            "consumer_key": self._get_api_value(self.consumer_key),
            "consumer_secret": self._get_api_value(self.consumer_secret),
            "oauth_token": self._get_api_value(self.oauth_token),
            "oauth_secret": self._get_api_value(self.oauth_secret),
            "queue_dir": self._get_path_value(self.queue_dir) or "queue",
            "uploaded_dir": self._get_path_value(self.uploaded_dir) or "uploaded",
            "ai_captions": {
                "enabled": self.ai_enabled.isChecked(),
                "gemini_api_key": self._get_api_value(self.ai_api_key),
                "model": self.ai_model.currentData(),
                "prompt": self.ai_prompt.toPlainText().strip() or "Write a short, casual caption for this image.",
            },
        }
        self.cfg.save()

        # Emit event so other modules know settings changed
        emit("settings.updated", {
            "has_tumblr_keys": self.cfg.has_tumblr_keys,
            "has_gemini_key": self.cfg.has_gemini_key,
        })

        QMessageBox.information(self, "Saved", "Settings saved successfully.")