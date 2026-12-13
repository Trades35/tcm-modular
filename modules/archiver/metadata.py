"""
Shared metadata builder for the Gallery / Videos / Text browsers.

V2 had three near-identical copies of this logic (~120 lines each) in
gallery/ui.py, videos/ui.py, and text/ui.py. This is the one version.
"""

import os
from pathlib import Path
from typing import Optional


def build_info_lines(
    filepath: str | Path,
    post_id: str,
    db_path: Optional[Path] = None,
    text_dir: Optional[Path] = None,
    media_type: str = "image",
) -> list[str]:
    """
    Compose the info panel lines for a downloaded file.

    `media_type` is "image" or "video" — determines which DB table to
    look in and which extras (dimensions vs. size only) to show.
    """
    from PIL import Image

    filepath = Path(filepath)
    lines: list[str] = []

    file_size = filepath.stat().st_size
    size_str = (
        f"{file_size / 1024:.1f} KB"
        if file_size < 1024 * 1024
        else f"{file_size / 1024 / 1024:.1f} MB"
    )

    if media_type == "image":
        try:
            with Image.open(filepath) as img:
                dims = f"{img.size[0]}x{img.size[1]}"
        except Exception:
            dims = "unknown"
        lines.append(f"📄 Post ID: {post_id}")
        lines.append(f"📁 Our file: {filepath.name}")
        lines.append(f"📐 Dimensions: {dims}")
        lines.append(f"💾 Size: {size_str}")
    else:
        lines.append(f"🎬 Post ID: {post_id}")
        lines.append(f"📁 Our file: {filepath.name}")
        lines.append(f"💾 Size: {size_str}")

    # ── DB lookup ───────────────────────────────────────────────
    db_url = db_tags = db_title = db_caption = ""
    db_downloaded = db_posted = ""
    original_name = ""

    if db_path and db_path.exists():
        import sqlite3
        try:
            conn = sqlite3.connect(str(db_path))
            conn.row_factory = sqlite3.Row
            c = conn.cursor()

            table = "downloaded_videos" if media_type == "video" else "downloaded_images"
            c.execute(
                f"SELECT downloaded_at, original_filename FROM {table} "
                f"WHERE filename = ? AND success = 1",
                (filepath.name,),
            )
            row = c.fetchone()
            if row:
                db_downloaded = row["downloaded_at"]
                original_name = row["original_filename"] or ""

            c.execute(
                "SELECT title, caption, tags, post_url FROM post_text WHERE post_id = ?",
                (post_id,),
            )
            text_row = c.fetchone()
            if text_row:
                db_url = text_row["post_url"] or ""
                db_tags = text_row["tags"] or ""
                db_title = text_row["title"] or ""
                db_caption = text_row["caption"] or ""

            c.execute(
                "SELECT post_date FROM processed_posts WHERE post_id = ?",
                (post_id,),
            )
            proc_row = c.fetchone()
            if proc_row and proc_row["post_date"]:
                db_posted = proc_row["post_date"]

            c.execute(
                f"SELECT content_hash FROM {table} WHERE filename = ?",
                (filepath.name,),
            )
            hash_row = c.fetchone()
            if hash_row and hash_row["content_hash"]:
                c.execute(
                    f"SELECT post_id, filename FROM {table} "
                    f"WHERE content_hash = ? AND filename != ?",
                    (hash_row["content_hash"], filepath.name),
                )
                dupes = c.fetchall()
                if dupes:
                    lines.append("")
                    kind = "video" if media_type == "video" else "image"
                    lines.append(f"🔄 Same {kind} also posted as:")
                    for d in dupes[:10]:
                        lines.append(f"   Post {d['post_id']} → {d['filename']}")
                    if len(dupes) > 10:
                        lines.append(f"   ... and {len(dupes) - 10} more")

            conn.close()
        except Exception:
            pass

    if original_name:
        lines.insert(2, f"📁 Original: {original_name}")

    # ── Text file fallback ──────────────────────────────────────
    txt_url = txt_type = txt_tags = txt_title = txt_body = txt_posted = ""

    text_file = text_dir / f"{post_id}.txt" if text_dir else None
    if text_file and text_file.exists():
        try:
            content = text_file.read_text(encoding="utf-8")
            for line in content.split("\n"):
                line = line.strip()
                if line.startswith("URL:") and not txt_url:
                    txt_url = line[4:].strip()
                elif line.startswith("Type:") and not txt_type:
                    txt_type = line[5:].strip()
                elif line.startswith("TAGS:") and not txt_tags:
                    txt_tags = line[6:].strip()
                elif line.startswith("Posted:") and not txt_posted:
                    txt_posted = line[7:].strip()

            title_match = content.split("TITLE:\n")
            if len(title_match) > 1:
                txt_title = title_match[1].split("\n\n")[0].strip()

            caption_match = content.split("CAPTION:\n")
            if len(caption_match) > 1:
                cap_end = caption_match[1].split("\n\n")[0]
                if cap_end.strip():
                    db_caption = cap_end.strip()

            body_match = content.split("BODY:\n")
            if len(body_match) > 1:
                txt_body = body_match[1].split("\n\n")[0].strip()
        except Exception:
            pass

    # ── Assemble ────────────────────────────────────────────────
    posted = db_posted or txt_posted
    if posted:
        lines.append(f"📅 Posted: {posted}")
    if db_downloaded:
        lines.append(f"📥 Downloaded: {db_downloaded}")

    url = db_url or txt_url
    if url:
        lines.append(f"🔗 URL: {url}")
    if txt_type:
        lines.append(f"📋 Type: {txt_type}")

    tags = db_tags or txt_tags
    if tags:
        lines.append(f"🏷 Tags: {tags}")

    title = db_title or txt_title
    if title:
        lines.append(f"📌 Title: {title}")

    if db_caption:
        clean = db_caption[:600] + ("..." if len(db_caption) > 600 else "")
        lines.append("")
        lines.append("📝 Caption:")
        lines.append(f"   {clean}")
    elif txt_body:
        clean = txt_body[:600] + ("..." if len(txt_body) > 600 else "")
        lines.append("")
        lines.append("📝 Body:")
        lines.append(f"   {clean}")

    return lines