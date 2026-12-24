"""Video and audio: what is said (with times) and what is seen, frame by frame. Uses FFmpeg and Whisper."""

import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .. import models
from ..config import settings
from .chunk import Chunk

# FFmpeg may only read the file it is given. Some formats can point to other files or addresses.
_SAFE = ["-protocol_whitelist", "file"]
MAX_FRAMES = 24
MAX_HOURS = 3


@dataclass
class Recording:
    kind: str
    mime: str
    duration: float
    width: int | None
    height: int | None
    has_sound: bool


def looks_like_media(head: bytes) -> bool:
    if head[4:8] == b"ftyp":
        return head[8:12] not in (b"heic", b"heix", b"mif1", b"msf1", b"avif", b"avis")
    return (
        head[:4] in (b"\x1a\x45\xdf\xa3", b"OggS", b"fLaC", b"\x30\x26\xb2\x75", b"\x00\x00\x01\xba")
        or (head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"))
        or (head[:4] == b"RIFF" and head[8:12] in (b"WAVE", b"AVI "))
        or head[:3] == b"ID3"
        or (head[:1] == b"\xff" and len(head) > 1 and head[1] not in (0xFE, 0xFF) and head[1] & 0xE0 == 0xE0)
    )


_MIME = {"matroska,webm": "webm", "mov,mp4,m4a,3gp,3g2,mj2": "mp4", "ogg": "ogg", "wav": "wav", "mp3": "mpeg", "flac": "flac"}
_MIME |= {"aac": "aac", "aiff": "aiff", "asf": "x-ms-wmv", "mpeg": "mpeg", "avi": "x-msvideo"}


def probe(path: Path) -> Recording | None:
    """What kind of recording this is, or None if FFmpeg can't read it."""
    r = subprocess.run(
        ["ffprobe", "-v", "error", *_SAFE, "-show_streams", "-show_format", "-of", "json", str(path)], capture_output=True, timeout=60
    )
    if r.returncode:
        return None
    d = json.loads(r.stdout or b"{}")
    streams, fmt = d.get("streams", []), d.get("format", {})
    # The cover picture of a song is a video stream too.
    video = next((s for s in streams if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    sound = any(s["codec_type"] == "audio" for s in streams)
    if not (video or sound):
        return None
    duration = float(fmt.get("duration") or 0) or _measure(path)
    if duration <= 0:
        return None
    kind = "video" if video else "audio"
    mime = f"{kind}/{_MIME.get(fmt.get('format_name', ''), 'x-unknown')}"
    size = (int(video["width"]), int(video["height"])) if video else (None, None)
    if video and any(abs(int(x.get("rotation", 0))) % 180 == 90 for x in video.get("side_data_list", [])):
        size = size[::-1]  # a phone held upright
    return Recording(kind, mime, duration, *size, sound)


def _measure(path: Path) -> float:
    """The length of a recording whose header doesn't say it, as browsers and streams leave it out."""
    r = subprocess.run(
        ["ffprobe", "-v", "error", *_SAFE, "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(path)],
        capture_output=True,
        timeout=300,
    )
    times = [float(t) for t in r.stdout.decode().replace(",", " ").split() if t[:1].isdigit()]
    return max(times) - min(times) if times else 0.0  # a cut from a live stream may start at any time


def frame(path: Path, at: float, dest: Path, size: int = 900) -> bool:
    r = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", *_SAFE, "-ss", f"{at:.2f}", "-i", str(path), "-frames:v", "1"]
        + ["-vf", f"scale='min({size},iw)':-2", "-f", "webp", "-y", str(dest)],
        capture_output=True,
        timeout=120,
    )
    return r.returncode == 0 and dest.exists() and dest.stat().st_size > 0


def frames(path: Path, duration: float) -> list[tuple[float, object]]:
    """(second, image vector) for frames spread over the video: one every 4 seconds, up to a limit."""
    count = max(1, min(MAX_FRAMES, round(duration / 4)))
    out = []
    with tempfile.TemporaryDirectory() as folder:
        for i in range(count):
            at, dest = duration * (i + 0.5) / count, Path(folder) / f"{i}.webp"
            if frame(path, at, dest, 448):
                out.append((at, models.embed_image(str(dest))))
    return out


def _sound(path: Path) -> np.ndarray:
    r = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", *_SAFE, "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
        capture_output=True,
        timeout=1800,
    )
    return np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768


def listen(path: Path) -> list[Chunk]:
    """The transcript in passages of about half a minute, each with the second it starts at."""
    if not settings.transcribe:
        return []
    sound = _sound(path)
    if len(sound) < 16000 // 4:
        return []
    out: list[Chunk] = []
    for start, text in models.transcribe(sound):
        last = out[-1] if out else None
        if last and len(last.body.split()) < 45 and start - last.at < 30:
            last.body += " " + text
        else:
            out.append(Chunk(None, None, text, start))
    return out
