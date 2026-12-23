"""Turns a stored file into text, page by page. Pages without a text layer are read with OCR."""

import csv
import io
import re
import subprocess
import threading
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import docx
import pypdfium2 as pdfium
from docx.table import Table
from PIL import Image, ImageOps

from ..config import settings

Image.MAX_IMAGE_PIXELS = settings.max_pixels
IMAGE_TYPES = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
    "GIF": "image/gif",
    "TIFF": "image/tiff",
}
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_MONTHS = "(?:January|February|March|April|May|June|July|August|September|October|November|December)"
_pdfium = threading.Lock()  # PDFium isn't thread-safe


class Unreadable(Exception):
    """The file can't be used. The message is shown to the user."""


@dataclass
class Page:
    number: int | None
    text: str
    ocr: bool = False


@dataclass
class Extracted:
    pages: list[Page] = field(default_factory=list)
    width: int | None = None
    height: int | None = None
    page_count: int | None = None


def sniff(path: Path, filename: str) -> tuple[str, str]:
    """(kind, mime) judged by content, not by the name or type the browser sent."""
    with path.open("rb") as f:
        head = f.read(8192)
    if head.startswith(b"%PDF-"):
        return "document", "application/pdf"
    if head.startswith(b"PK"):
        try:
            with zipfile.ZipFile(path) as z:
                if "word/document.xml" in z.namelist():
                    if sum(i.file_size for i in z.infolist()) > 300_000_000:
                        raise Unreadable("That Word file is too large when unpacked.")
                    return "document", DOCX
        except zipfile.BadZipFile:
            pass
    try:
        with Image.open(path) as im:
            if im.format in IMAGE_TYPES:
                return "image", IMAGE_TYPES[im.format]
    except Image.DecompressionBombError as e:
        raise Unreadable("That image has too many pixels.") from e
    except Exception:  # noqa: S110 - not an image, so try text
        pass
    if Path(filename).suffix.lower() in (".txt", ".md", ".markdown", ".csv") and b"\0" not in head:
        return "document", "text/plain"
    raise Unreadable("This type isn't supported. Use images, PDF, Word (.docx), Markdown or text files.")


def _tesseract(im: Image.Image) -> str:
    """OCR that drops words Tesseract isn't sure of, so photo texture doesn't turn into nonsense."""
    buf = io.BytesIO()
    im.convert("L").save(buf, "PNG")
    out = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", settings.ocr_languages, "--psm", "3", "tsv"],
        input=buf.getvalue(),
        capture_output=True,
        timeout=120,
        check=True,
    ).stdout.decode("utf-8", "replace")
    lines: dict[tuple, list[str]] = {}
    for r in csv.DictReader(io.StringIO(out), delimiter="\t", quoting=csv.QUOTE_NONE):
        if (r["text"] or "").strip() and float(r["conf"]) >= 45:
            lines.setdefault((int(r["block_num"]), int(r["par_num"]), int(r["line_num"])), []).append(r["text"])
    text, last = [], None
    for (block, par, _), words in lines.items():
        if last is not None and last != (block, par):
            text.append("")
        text.append(" ".join(words))
        last = (block, par)
    # A narrow "1" before a month is often read as a bar: "| June 2025".
    return re.sub(rf"(?<![^\s])[|lI](?= {_MONTHS}\b)", "1", "\n".join(text))


def read_image(path: Path) -> Extracted:
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        w, h = im.size
        im.thumbnail((2400, 2400))
        text = _tesseract(im)
    # A sign or a poster has real words. A lone "wy" is noise from a texture.
    if len(re.findall(r"[A-Za-z]{3,}", text)) < 2:
        text = ""
    return Extracted([Page(None, text, True)] if text else [], w, h)


def read_pdf(path: Path) -> Extracted:
    out = Extracted()
    with _pdfium:
        try:
            pdf = pdfium.PdfDocument(path)
        except pdfium.PdfiumError as e:
            raise Unreadable("This PDF is damaged or protected by a password.") from e
        out.page_count = len(pdf)
        if out.page_count > settings.max_pages:
            pdf.close()
            raise Unreadable(f"This PDF has {out.page_count} pages. The limit is {settings.max_pages}.")
    try:
        for i in range(out.page_count):
            with _pdfium:
                page = pdf[i]
                text = page.get_textpage().get_text_bounded().replace("\r\n", "\n").replace("\ufffe", "-")
                scan = None
                if len(re.sub(r"\W", "", text)) < 40:
                    long_side = max(page.get_size())
                    scan = page.render(scale=min(300 / 72, 5000 / long_side)).to_pil()
            if scan is not None:
                seen = _tesseract(scan)
                if len(seen) > len(text.strip()):
                    out.pages.append(Page(i + 1, seen, True))
                    continue
            out.pages.append(Page(i + 1, text))
    finally:
        with _pdfium:
            pdf.close()
    return out


def read_docx(path: Path) -> Extracted:
    try:
        d = docx.Document(str(path))
    except Exception as e:
        raise Unreadable("This Word file is damaged.") from e
    parts = []
    for block in d.iter_inner_content():
        if isinstance(block, Table):
            rows = [" | ".join(c.text.strip().replace("\n", " ") for c in row.cells) for row in block.rows]
            parts.append("\n".join(rows))
        elif t := block.text.strip():
            style = (block.style.name or "") if block.style else ""
            m = re.match(r"Heading (\d)", style)
            parts.append(f"{'#' * int(m[1])} {t}" if m else f"# {t}" if style == "Title" else t)
    return Extracted([Page(None, "\n\n".join(parts))])


def read_text(path: Path) -> Extracted:
    return Extracted([Page(None, path.read_text("utf-8", "replace"))])


def read(path: Path, kind: str, mime: str) -> Extracted:
    if kind == "image":
        return read_image(path)
    return {"application/pdf": read_pdf, DOCX: read_docx}.get(mime, read_text)(path)


def make_preview(path: Path, mime: str, dest: Path, size: int = 900, page: int = 0) -> bool:
    """A small WebP of the image, or of one PDF page. False when the type has no picture."""
    if mime == "application/pdf":
        with _pdfium:
            pdf = pdfium.PdfDocument(path)
            try:
                if page >= len(pdf):
                    return False
                p = pdf[page]
                im = p.render(scale=size / max(p.get_size())).to_pil()
            finally:
                pdf.close()
    elif mime.startswith("image/"):
        with Image.open(path) as src:
            im = ImageOps.exif_transpose(src)
            im = im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB")
    else:
        return False
    im.thumbnail((size, size))
    im.save(dest, "WEBP", quality=82)
    return True
