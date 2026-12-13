"""Pure-function tests for service.py extraction helpers."""

from modules.archiver.service import extract_media, extract_post_text


def test_extract_media_npf_image():
    post = {
        "content": [
            {"type": "image", "media": [{"url": "https://64.media.tumblr.com/a.jpg", "width": 800}]},
        ]
    }
    images, videos = extract_media(post)
    assert images == ["https://64.media.tumblr.com/a.jpg"]
    assert videos == []


def test_extract_media_npf_video_dict_and_list():
    post = {
        "content": [
            {"type": "video", "media": {"url": "https://va.media.tumblr.com/a.mp4"}},
            {"type": "video", "media": [{"url": "https://va.media.tumblr.com/b.mp4"}]},
        ]
    }
    images, videos = extract_media(post)
    assert images == []
    assert "https://va.media.tumblr.com/a.mp4" in videos
    assert "https://va.media.tumblr.com/b.mp4" in videos


def test_extract_media_dedupes():
    post = {
        "content": [
            {"type": "image", "media": [{"url": "https://x.tumblr.com/a.jpg", "width": 100, "height": 100}]},
            {"type": "image", "media": [{"url": "https://x.tumblr.com/a.jpg", "width": 100, "height": 100}]},
        ]
    }
    images, _ = extract_media(post)
    assert images == ["https://x.tumblr.com/a.jpg"]


def test_extract_media_legacy_photos_array():
    post = {
        "type": "photo",
        "photos": [
            {"original_size": {"url": "https://x.tumblr.com/orig.jpg"}},
        ],
    }
    images, _ = extract_media(post)
    assert images == ["https://x.tumblr.com/orig.jpg"]


def test_extract_media_picks_largest_variant():
    """Multiple size variants of the same image → only the largest is used."""
    post = {
        "content": [
            {
                "type": "image",
                "media": [
                    {"url": "https://x.tumblr.com/small.jpg", "width": 75, "height": 75},
                    {"url": "https://x.tumblr.com/medium.jpg", "width": 500, "height": 500},
                    {"url": "https://x.tumblr.com/large.jpg", "width": 1280, "height": 1280},
                ],
            },
        ]
    }
    images, _ = extract_media(post)
    assert images == ["https://x.tumblr.com/large.jpg"]


def test_extract_media_multiple_real_images():
    """Separate image blocks → all captured, one per block."""
    post = {
        "content": [
            {"type": "image", "media": [{"url": "https://x.tumblr.com/a.jpg", "width": 800, "height": 600}]},
            {"type": "image", "media": [{"url": "https://x.tumblr.com/b.jpg", "width": 800, "height": 600}]},
        ]
    }
    images, _ = extract_media(post)
    assert len(images) == 2
    assert "https://x.tumblr.com/a.jpg" in images
    assert "https://x.tumblr.com/b.jpg" in images


def test_extract_post_text_npf():
    post = {
        "content": [
            {"type": "text", "text": "Hello world"},
            {"type": "text", "text": "Second para"},
        ],
        "tags": ["one", "two"],
        "post_url": "https://x.tumblr.com/post/1",
        "date": "2024-01-01",
        "type": "text",
    }
    info = extract_post_text(post)
    assert info["body"] == "Hello world\n\nSecond para"
    assert info["tags"] == "one, two"
    assert info["post_url"] == "https://x.tumblr.com/post/1"
    assert info["post_type"] == "text"


def test_extract_post_text_legacy_body():
    post = {"body": "<p>Legacy body</p>", "type": "text"}
    info = extract_post_text(post)
    assert info["body"] == "<p>Legacy body</p>"
    assert info["post_type"] == "text"