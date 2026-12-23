"""Sends originals and previews. The callers check access first."""

from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import FileResponse

from . import storage
from .ingest import extract

PRIVATE = {"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"}


def send_original(a: dict, inline: bool = False) -> FileResponse:
    show = inline and (a["mime"] == "application/pdf" or a["mime"].startswith(("image/", "video/", "audio/")))
    disposition = f"{'inline' if show else 'attachment'}; filename*=UTF-8''{quote(a['filename'], safe='')}"
    return FileResponse(storage.original(a["storage_key"]), media_type=a["mime"], headers=PRIVATE | {"Content-Disposition": disposition})


def send_preview(a: dict, size: str = "thumb", page: int = 1) -> FileResponse:
    """A WebP of the image, of one PDF page or of a video frame. Made on first use, then kept."""
    path = storage.preview(a["storage_key"], "thumb" if size == "thumb" and page == 1 else f"{size}{page}")
    if not path.exists() and not _make(a, path, size, page):
        raise HTTPException(404, "This file has no preview.")
    return FileResponse(path, media_type="image/webp", headers=PRIVATE)


def _make(a: dict, path: Path, size: str, page: int) -> bool:
    if page > (a["pages"] or 1):
        return False
    part = path.with_name(f"{path.name}.{uuid4().hex}.part")  # several people may open the same page at once
    try:
        made = extract.make_preview(storage.original(a["storage_key"]), a["mime"], part, 900 if size == "thumb" else 1800, page - 1)
        if made:
            part.replace(path)
        return made
    except Exception:
        return False
    finally:
        part.unlink(missing_ok=True)
