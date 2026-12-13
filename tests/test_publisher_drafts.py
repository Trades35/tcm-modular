"""Smoke tests for PublisherDatabase drafts table."""

import tempfile
from pathlib import Path

import pytest

from modules.publisher.database import PublisherDatabase


@pytest.fixture
def db():
    with tempfile.TemporaryDirectory() as tmp:
        with PublisherDatabase(Path(tmp) / "test.db") as db:
            yield db


def test_empty_list(db: PublisherDatabase):
    assert db.list_drafts() == []


def test_create_and_fetch(db: PublisherDatabase):
    blocks = [{"type": "text", "text": "hello"}, {"type": "image", "url": "x"}]
    draft_id = db.create_draft(
        blog_name="luxdollhouse",
        title="My title",
        body_blocks=blocks,
        tags="test, tags",
        state="queue",
        mature_label="adult",
        mature_sub_labels=["drugs", "violence"],
        media_identifiers={"img_1": "/tmp/x.jpg"},
    )

    draft = db.get_draft(draft_id)
    assert draft is not None
    assert draft["blog_name"] == "luxdollhouse"
    assert draft["title"] == "My title"
    assert draft["body_blocks"] == blocks
    assert draft["tags"] == "test, tags"
    assert draft["state"] == "queue"
    assert draft["mature_label"] == "adult"
    assert draft["mature_sub_labels"] == ["drugs", "violence"]
    assert draft["media_identifiers"] == {"img_1": "/tmp/x.jpg"}


def test_update_fields(db: PublisherDatabase):
    draft_id = db.create_draft(blog_name="x", title="old")
    db.update_draft(draft_id, title="new", tags="new, tags")
    draft = db.get_draft(draft_id)
    assert draft is not None
    assert draft["title"] == "new"
    assert draft["tags"] == "new, tags"


def test_update_does_not_clobber_null(db: PublisherDatabase):
    draft_id = db.create_draft(blog_name="x", title="keep me")
    db.update_draft(draft_id, tags="just, tags")
    draft = db.get_draft(draft_id)
    assert draft is not None
    assert draft["title"] == "keep me"  # unchanged
    assert draft["tags"] == "just, tags"


def test_delete_draft(db: PublisherDatabase):
    draft_id = db.create_draft(blog_name="x")
    assert db.delete_draft(draft_id) is True
    assert db.get_draft(draft_id) is None
    assert db.delete_draft(draft_id) is False  # already gone


def test_list_by_blog(db: PublisherDatabase):
    db.create_draft(blog_name="a", title="1")
    db.create_draft(blog_name="b", title="2")
    db.create_draft(blog_name="a", title="3")
    a_drafts = db.list_drafts(blog_name="a")
    b_drafts = db.list_drafts(blog_name="b")
    assert len(a_drafts) == 2
    assert len(b_drafts) == 1
    assert all(d["blog_name"] == "a" for d in a_drafts)