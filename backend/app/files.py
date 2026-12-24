"""Sends originals and previews. The callers check access first."""

from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from fastapi import HTTPException, Request, Response
from fastapi.responses import FileResponse

from . import storage
from .ingest import extract


def _send(request: Request, path: Path, tag: str, mime: str, more: dict | None = None) -> Response:
    """The browser may keep the file, but has to ask each time: the version or the person's access may have changed."""
    tag = f'"{tag}"'
    headers = {"Cache-Control": "private, no-cache", "ETag": tag, "X-Content-Type-Options": "nosniff"} | (more or {})
    known = [t.strip().removeprefix("W/") for t in request.headers.get("if-none-match", "").split(",")]
    if tag in known:
        return Response(status_code=304, headers=headers)
    return FileResponse(path, media_type=mime, headers=headers)


def send_original(request: Request, a: dict, inline: bool = False, name: str | None = None) -> Response:
    show = inline and (a["mime"] == "application/pdf" or a["mime"].startswith(("image/", "video/", "audio/")))
    disposition = f"{'inline' if show else 'attachment'}; filename*=UTF-8''{quote(name or a['filename'], safe='')}"
    return _send(request, storage.original(a["storage_key"]), a["storage_key"], a["mime"], {"Content-Disposition": disposition})


def send_preview(request: Request, a: dict, size: str = "thumb", page: int = 1) -> Response:
    """A WebP of the image, of one PDF page or of a video frame. Made on first use, then kept."""
    path = storage.preview(a["storage_key"], "thumb" if size == "thumb" and page == 1 else f"{size}{page}")
    if not path.exists() and not _make(a, path, size, page):
        raise HTTPException(404, "This file has no preview.")
    return _send(request, path, path.name, "image/webp")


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
