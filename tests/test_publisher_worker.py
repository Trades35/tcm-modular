"""Smoke tests for Publisher workers."""

import pytest
from unittest.mock import patch
from PySide6.QtCore import QCoreApplication
from modules.publisher.worker import PostWorker, AICaptionWorker


@pytest.fixture(scope="session")
def qapp():
    app = QCoreApplication.instance()
    if app is None:
        app = QCoreApplication([])
    yield app


def test_post_worker_missing_keys(qapp):
    """Ensure worker fails gracefully if no API keys are set."""
    worker = PostWorker("test-blog", payload={"content": []})
    
    # We mock the config to be empty
    with patch("modules.publisher.worker.PublisherService") as MockService:
        instance = MockService.return_value
        instance.is_ready = False
        
        results = []
        worker.post_complete.connect(lambda success, err: results.append((success, err)))
        
        # We have to call run directly since we don't want to spin the event loop
        worker.run()
        
        assert len(results) == 1
        assert results[0][0] is False
        assert "API keys not configured" in results[0][1]


def test_ai_caption_worker_disabled(qapp):
    """Ensure worker does nothing if AI is disabled."""
    worker = AICaptionWorker("/fake/path.jpg")
    
    with patch("modules.publisher.worker.get_config") as mock_cfg:
        mock_cfg.return_value.ai_enabled = False
        mock_cfg.return_value.has_gemini_key = False
        
        results = []
        worker.caption_ready.connect(lambda path, cap: results.append((path, cap)))
        
        worker.run()
        
        assert len(results) == 1
        assert results[0][1] == ""  # empty caption
    