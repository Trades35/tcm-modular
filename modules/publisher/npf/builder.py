"""
NPF post builder — assembles blocks into a complete NPF payload.
"""

from typing import List, Dict, Any, Optional
from .types import TextBlock, ImageBlock, VideoBlock, LinkBlock, AudioBlock


class NPFBuilder:
    """Builds NPF posts from blocks."""

    def __init__(self):
        self.blocks: List[Dict[str, Any]] = []
        self.tags: List[str] = []
        self.state: str = "queue"
        self.mature_label: Optional[str] = None

    def add_text(self, text: str, subtype: Optional[str] = None, formatting: Optional[List[Dict[str, Any]]] = None) -> "NPFBuilder":
        block = TextBlock(text=text, subtype=subtype, formatting=formatting)
        self.blocks.append(block.to_dict())
        return self

    def add_image(self, url: str, width: Optional[int] = None, height: Optional[int] = None, alt_text: Optional[str] = None) -> "NPFBuilder":
        block = ImageBlock(url=url, width=width, height=height, alt_text=alt_text)
        self.blocks.append(block.to_dict())
        return self

    def add_video(self, url: str, width: Optional[int] = None, height: Optional[int] = None) -> "NPFBuilder":
        block = VideoBlock(url=url, width=width, height=height)
        self.blocks.append(block.to_dict())
        return self

    def add_media(self, identifier: str, mime_type: str, is_video: bool = False) -> "NPFBuilder":
        if is_video:
            block = {
                "type": "video",
                "media": {
                    "identifier": identifier,
                    "type": mime_type
                }
            }
        else:
            block = {
                "type": "image",
                "media": [
                    {
                        "identifier": identifier,
                        "type": mime_type
                    }
                ]
            }
        self.blocks.append(block)
        return self

    def add_link(self, url: str, title: Optional[str] = None, description: Optional[str] = None, image: Optional[str] = None) -> "NPFBuilder":
        block = LinkBlock(url=url, title=title, description=description, image=image)
        self.blocks.append(block.to_dict())
        return self

    def add_audio(self, url: str, title: Optional[str] = None, artist: Optional[str] = None, album: Optional[str] = None) -> "NPFBuilder":
        block = AudioBlock(url=url, title=title, artist=artist, album=album)
        self.blocks.append(block.to_dict())
        return self

    def set_tags(self, tags: List[str]) -> "NPFBuilder":
        self.tags = tags
        return self

    def set_state(self, state: str) -> "NPFBuilder":
        self.state = state
        return self

    def set_mature_label(self, label: str) -> "NPFBuilder":
        self.mature_label = label
        return self

    def build(self) -> Dict[str, Any]:
        """Build the complete NPF payload matching strict linear layout requirements."""
        cleaned_blocks = []
        for block in self.blocks:
            b_type = block.get("type")
            if b_type in ("image", "video") and "media" in block:
                media_data = block["media"]
                if isinstance(media_data, list) and len(media_data) > 0:
                    media_data = media_data[0]
                if isinstance(media_data, dict) and "identifier" in media_data:
                    media_obj = {"identifier": media_data["identifier"]}
                    # Keep the MIME type — Tumblr's own NPF docs and every
                    # working example always include `type` alongside
                    # `identifier` for attached (multipart) media. Stripping
                    # it is what was causing the persistent 400 / code 8001.
                    if media_data.get("type"):
                        media_obj["type"] = media_data["type"]
                    if media_data.get("width"):
                        media_obj["width"] = media_data["width"]
                    if media_data.get("height"):
                        media_obj["height"] = media_data["height"]

                    # Per the NPF spec: image blocks require `media` to be an
                    # ARRAY of media objects; video blocks require `media` to
                    # be a SINGLE media object (not wrapped in a list).
                    block_copy = {
                        "type": b_type,
                        "media": [media_obj] if b_type == "image" else media_obj,
                    }
                    if self.mature_label and b_type in ("image", "video"):
                        block_copy["label"] = self.mature_label
                    cleaned_blocks.append(block_copy)
                    continue
            cleaned_blocks.append(block)

        # ── 🍏 THE FIX: Maps every index to its own linear line row ──
        display_rows = [{"blocks": [i]} for i in range(len(cleaned_blocks))]
        display_layout = [
            {
                "type": "rows",
                "display": display_rows
            }
        ]

        payload = {
            "content": cleaned_blocks,
            "state": self.state,
            "layout": display_layout  
        }
        
        if self.tags:
            if isinstance(self.tags, list):
                payload["tags"] = ", ".join(self.tags)
            else:
                payload["tags"] = str(self.tags)

        return payload


    def clear(self) -> "NPFBuilder":
        self.blocks = []
        self.tags = []
        self.state = "queue"
        self.mature_label = None
        return self