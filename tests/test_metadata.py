"""Smoke tests for build_info_lines."""

import tempfile
from pathlib import Path

from PIL import Image

from modules.archiver.metadata import build_info_lines


def test_image_metadata_without_db():
    with tempfile.TemporaryDirectory() as tmp:
        img_path = Path(tmp) / "12345_1.jpg"
        Image.new("RGB", (640, 480), "red").save(img_path)

        lines = build_info_lines(img_path, "12345", media_type="image")
        text = "\n".join(lines)

        assert "Post ID: 12345" in text
        assert "640x480" in text
        assert "Our file: 12345_1.jpg" in text


def test_video_metadata_without_db():
    with tempfile.TemporaryDirectory() as tmp:
        vid_path = Path(tmp) / "99999_video_1.mp4"
        vid_path.write_bytes(b"x" * 2048)

        lines = build_info_lines(vid_path, "99999", media_type="video")
        text = "\n".join(lines)

        assert "Post ID: 99999" in text
        assert "Our file: 99999_video_1.mp4" in text
        assert "Dimensions" not in text