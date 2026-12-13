"""
NPF post builder — assembles blocks into a complete NPF payload.
"""

import json
from typing import List, Dict, Any, Optional
from .types import TextBlock, ImageBlock, VideoBlock, LinkBlock, AudioBlock


class NPFBuilder:
    """Builds NPF posts from blocks."""

    VALID_STATES = {"published", "queue", "draft"}
    VALID_MATURE_LABELS = {"safe", "adult"}

    def __init__(self):
        self.blocks: List[Dict[str, Any]] = []
        self.tags: List[str] = []
        self.state: str = "queue"
        self.mature_label: Optional[str] = None
        self.mature_sub_labels: List[str] = []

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
        if state not in self.VALID_STATES:
            raise ValueError(f"Invalid state: {state}. Must be one of {self.VALID_STATES}")
        self.state = state
        return self

    def set_mature_label(self, label: str) -> "NPFBuilder":
        if label not in self.VALID_MATURE_LABELS:
            raise ValueError(f"Invalid mature label: {label}. Must be one of {self.VALID_MATURE_LABELS}")
        self.mature_label = label
        return self

    def set_mature_sub_labels(self, labels: List[str]) -> "NPFBuilder":
        """Set sub-labels (drugs, violence, sexual) for mature content."""
        self.mature_sub_labels = labels
        return self

    def validate(self) -> Optional[str]:
        """
        Check if the payload is valid before sending.
        Returns None if valid, or an error string if invalid.
        """
        if not self.blocks:
            return "Post has no content."
        if self.state not in self.VALID_STATES:
            return f"Invalid state: {self.state}"
        if self.mature_label and self.mature_label not in self.VALID_MATURE_LABELS:
            return f"Invalid mature label: {self.mature_label}"
        if len(self.tags) > 30:
            return f"Too many tags ({len(self.tags)}). Maximum is 30."
        return None

    def build(self) -> Dict[str, Any]:
        """Build the complete NPF payload."""
        cleaned_blocks = []
        for block in self.blocks:
            b_type = block.get("type")
            if b_type in ("image", "video") and "media" in block:
                media_data = block["media"]
                if isinstance(media_data, list) and len(media_data) > 0:
                    media_data = media_data[0]
                
                if isinstance(media_data, dict) and "identifier" in media_data:
                    media_obj = {"identifier": media_data["identifier"]}
                    if media_data.get("type"):
                        media_obj["type"] = media_data["type"]
                    if media_data.get("width"):
                        media_obj["width"] = media_data["width"]
                    if media_data.get("height"):
                        media_obj["height"] = media_data["height"]

                    block_copy = {
                        "type": b_type,
                        "media": [media_obj] if b_type == "image" else media_obj,
                    }
                    
                    if self.mature_label and b_type in ("image", "video"):
                        block_copy["label"] = self.mature_label
                        if self.mature_label == "adult" and self.mature_sub_labels:
                            block_copy["sub_labels"] = self.mature_sub_labels
                            
                    cleaned_blocks.append(block_copy)
                    continue
            cleaned_blocks.append(block)

        # Map every index to its own linear line row (The Apple Fix)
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
            payload["tags"] = ", ".join(self.tags) if isinstance(self.tags, list) else str(self.tags)

        return payload

    def clear(self) -> "NPFBuilder":
        self.blocks = []
        self.tags = []
        self.state = "queue"
        self.mature_label = None
        self.mature_sub_labels = []
        return self