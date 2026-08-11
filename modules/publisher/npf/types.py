"""
NPF block types — data classes for each block type.
"""

from dataclasses import dataclass
from typing import Optional, List, Dict, Any


@dataclass
class TextBlock:
    """Text block for NPF posts."""
    text: str
    subtype: Optional[str] = None  # e.g. "heading1", "heading2", "quote", "quirky", "chat", "indented", "ordered-list-item", "unordered-list-item"
    formatting: Optional[List[Dict[str, Any]]] = None  # INLINE ranges only: bold/italic/strikethrough/small/link/mention/color, each with start/end offsets

    def to_dict(self) -> Dict[str, Any]:
        result = {"type": "text", "text": self.text}
        if self.subtype:
            result["subtype"] = self.subtype
        if self.formatting:
            result["formatting"] = self.formatting
        return result


@dataclass
class ImageBlock:
    """
    Image block for NPF posts.
    Provide either `url` (for already-hosted images) OR `identifier` + `mime_type`
    (for a file being attached inline in the same multipart request).
    """
    url: Optional[str] = None
    identifier: Optional[str] = None
    mime_type: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    alt_text: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        if self.identifier:
            media: Dict[str, Any] = {"identifier": self.identifier}
            if self.mime_type:
                media["type"] = self.mime_type
            if self.width:
                media["width"] = self.width
            if self.height:
                media["height"] = self.height
            result = {"type": "image", "media": [media]}
        else:
            result = {"type": "image", "url": self.url}
            if self.width:
                result["width"] = self.width
            if self.height:
                result["height"] = self.height
        if self.alt_text:
            result["alt_text"] = self.alt_text
        return result


@dataclass
class VideoBlock:
    """
    Video block for NPF posts.
    Provide either `url` (for already-hosted video) OR `identifier` + `mime_type`
    (for a file being attached inline in the same multipart request).
    """
    url: Optional[str] = None
    identifier: Optional[str] = None
    mime_type: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    poster: Optional[List[Dict[str, str]]] = None

    def to_dict(self) -> Dict[str, Any]:
        if self.identifier:
            media: Dict[str, Any] = {"identifier": self.identifier}
            if self.mime_type:
                media["type"] = self.mime_type
            if self.width:
                media["width"] = self.width
            if self.height:
                media["height"] = self.height
            result = {"type": "video", "media": media}
        else:
            result = {"type": "video", "url": self.url}
            if self.width:
                result["width"] = self.width
            if self.height:
                result["height"] = self.height
        if self.poster:
            result["poster"] = self.poster
        return result


@dataclass
class LinkBlock:
    """Link block for NPF posts."""
    url: str
    title: Optional[str] = None
    description: Optional[str] = None
    image: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        result = {"type": "link", "url": self.url}
        if self.title:
            result["title"] = self.title
        if self.description:
            result["description"] = self.description
        if self.image:
            result["image"] = self.image
        return result


@dataclass
class AudioBlock:
    """Audio block for NPF posts."""
    url: str
    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        result = {"type": "audio", "url": self.url}
        if self.title:
            result["title"] = self.title
        if self.artist:
            result["artist"] = self.artist
        if self.album:
            result["album"] = self.album
        return result