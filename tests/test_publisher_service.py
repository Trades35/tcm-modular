"""Smoke tests for PublisherService."""

import pytest
from unittest.mock import patch, MagicMock
from modules.publisher.service import PublisherService


@pytest.fixture
def service():
    # Bypass OAuth setup for pure logic tests
    with patch.object(PublisherService, "_init_oauth", return_value=None):
        s = PublisherService(blog_name="test-blog")
        # Fake the oauth object so is_ready returns True
        s._oauth = MagicMock()
        yield s


def test_clean_blog_name(service: PublisherService):
    service.blog_name = "https://luxdollhouse.tumblr.com/"
    assert service._clean_blog_name() == "luxdollhouse"


def test_parse_error_known_code():
    mock_resp = MagicMock()
    mock_resp.status_code = 400
    mock_resp.json.return_value = {
        "meta": {"status": 400, "msg": "Bad Request"},
        "errors": [{"code": 8004, "title": "Limit Exceeded", "detail": "Too many tags"}]
    }
    err = PublisherService._parse_error_response(mock_resp)
    assert "Too many tags" in err


def test_parse_error_unknown_code():
    mock_resp = MagicMock()
    mock_resp.status_code = 400
    mock_resp.json.return_value = {
        "errors": [{"code": 9999, "title": "Weird Error", "detail": "Something broke"}]
    }
    err = PublisherService._parse_error_response(mock_resp)
    assert "Weird Error" in err
    assert "Something broke" in err


def test_parse_error_fallback_json():
    mock_resp = MagicMock()
    mock_resp.status_code = 401
    mock_resp.json.return_value = {"meta": {"msg": "Unauthorized"}}
    err = PublisherService._parse_error_response(mock_resp)
    assert "Unauthorized" in err


def test_parse_error_fallback_text():
    mock_resp = MagicMock()
    mock_resp.status_code = 502
    mock_resp.json.side_effect = ValueError("Not JSON")
    mock_resp.text = "Bad Gateway"
    err = PublisherService._parse_error_response(mock_resp)
    assert "HTTP 502" in err
    assert "Bad Gateway" in err