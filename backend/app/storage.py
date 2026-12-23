"""Original files and their previews on disk. Names on disk never come from the user."""

import hashlib
import shutil
import uuid
from pathlib import Path
from typing import BinaryIO

from fastapi import HTTPException

from .config import settings


def _path(folder: str, key: str) -> Path:
    p = settings.data_dir / folder / key[:2] / key
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def original(key: str) -> Path:
    return _path("originals", key)


def preview(key: str, name: str = "thumb") -> Path:
    return _path("previews", f"{key}-{name}.webp")


def save(src: BinaryIO) -> tuple[str, int, str]:
    """Streams the upload to disk. Returns its key, size and SHA-256."""
    key, limit = uuid.uuid4().hex, settings.max_upload_mb * 1024 * 1024
    h, size, path = hashlib.sha256(), 0, original(key)
    try:
        with path.open("wb") as out:
            while block := src.read(1024 * 1024):
                size += len(block)
                if size > limit:
                    raise HTTPException(413, f"That file is larger than {settings.max_upload_mb} MB.")
                h.update(block)
                out.write(block)
        if not size:
            raise HTTPException(422, "That file is empty.")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return key, size, h.hexdigest()


def delete(key: str) -> None:
    original(key).unlink(missing_ok=True)
    for p in preview(key).parent.glob(f"{key}-*"):
        p.unlink(missing_ok=True)


def copy(key: str) -> str:
    new = uuid.uuid4().hex
    shutil.copyfile(original(key), original(new))
    return new
