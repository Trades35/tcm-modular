"""Smoke tests for ArchiverDatabase."""

import tempfile
from pathlib import Path

import pytest

from modules.archiver.database import ArchiverDatabase


@pytest.fixture
def db():
    with tempfile.TemporaryDirectory() as tmp:
        with ArchiverDatabase(Path(tmp) / "test.db") as db:
            yield db


def test_empty_status(db: ArchiverDatabase):
    status = db.get_status()
    assert status["total_images"] == 0
    assert status["total_videos"] == 0
    assert status["total_processed"] == 0
    assert status["failed_count"] == 0


def test_record_image_and_query(db: ArchiverDatabase):
    db.record_download(
        post_id="123",
        media_url="https://example.tumblr.com/img.jpg",
        filename="123_1.jpg",
        file_size=4096,
        content_hash="abc123",
        media_type="image",
        width=800,
        height=600,
    )
    assert db.is_image_downloaded("https://example.tumblr.com/img.jpg")
    assert db.is_duplicate_by_hash("abc123", "image") == "123_1.jpg"


def test_processed_posts_roundtrip(db: ArchiverDatabase):
    assert not db.is_post_processed("42")
    db.record_post_processed("42", post_type="photo", post_date="2024-01-01")
    assert db.is_post_processed("42")


def test_failed_downloads_count(db: ArchiverDatabase):
    db.record_failed_download("1", "https://x/y.jpg", "HTTP 500", "image")
    db.record_failed_download("2", "https://x/z.mp4", "timeout", "video")
    assert db.get_status()["failed_count"] == 2


def test_post_text_roundtrip(db: ArchiverDatabase):
    db.save_post_text("10", "Title", "Body", "Caption", "tag1, tag2", "https://tumblr.com/post/10", "2024-01-01")
    row = db.conn.execute("SELECT title, tags FROM post_text WHERE post_id = ?", ("10",)).fetchone()
    assert row["title"] == "Title"
    assert row["tags"] == "tag1, tag2"