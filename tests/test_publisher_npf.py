"""Smoke tests for NPFBuilder and types."""

import pytest
from modules.publisher.npf import NPFBuilder


def test_builder_empty():
    builder = NPFBuilder()
    assert builder.validate() == "Post has no content."


def test_builder_text_only():
    builder = NPFBuilder().add_text("hello")
    assert builder.validate() is None
    payload = builder.build()
    assert len(payload["content"]) == 1
    assert payload["content"][0]["text"] == "hello"


def test_builder_invalid_state():
    builder = NPFBuilder().add_text("x")
    with pytest.raises(ValueError):
        builder.set_state("invalid_state_here")


def test_builder_too_many_tags():
    builder = NPFBuilder().add_text("x").set_tags([f"tag{i}" for i in range(31)])
    assert "Too many tags" in builder.validate()


def test_builder_mature_sublabels():
    builder = (
        NPFBuilder()
        .add_media("img_1", "image/jpeg")
        .set_mature_label("adult")
        .set_mature_sub_labels(["drugs", "violence"])
    )
    payload = builder.build()
    block = payload["content"][0]
    assert block["label"] == "adult"
    assert "drugs" in block["sub_labels"]
    assert "violence" in block["sub_labels"]