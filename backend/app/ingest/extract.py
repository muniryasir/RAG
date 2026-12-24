"""Turns a stored file into text, page by page. Pages without a text layer are read with OCR."""

import csv
import io
import re
import subprocess
import threading
import warnings
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import docx
import pypdfium2 as pdfium
from PIL import Image, ImageOps

from ..config import settings
from . import media
from .chunk import Page

Image.MAX_IMAGE_PIXELS = settings.max_pixels
warnings.simplefilter("ignore", Image.DecompressionBombWarning)  # sniff() checks the size itself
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
class Extracted:
    pages: list[Page] = field(default_factory=list)
    width: int | None = None
    height: int | None = None
    page_count: int | None = None
    duration: float | None = None
    spoken: list = field(default_factory=list)  # passages of a transcript
    views: list = field(default_factory=list)  # (second or None, image vector)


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
            if im.width * im.height > settings.max_pixels:
                raise Unreadable(f"That image has more than {settings.max_pixels // 1_000_000} million pixels.")
            if im.format in IMAGE_TYPES:
                return "image", IMAGE_TYPES[im.format]
    except Unreadable:
        raise
    except Image.DecompressionBombError as e:
        raise Unreadable("That image has too many pixels.") from e
    except Exception:  # noqa: S110 - not an image, so try text
        pass
    text = Path(filename).suffix.lower() in (".txt", ".md", ".markdown", ".csv")
    if text and b"\0" not in head:  # some letters of old Windows texts look like the start of an MP3
        return "document", "text/plain"
    if media.looks_like_media(head) and (rec := media.probe(path)):
        if rec.duration > media.MAX_HOURS * 3600:
            raise Unreadable(f"Recordings can be up to {media.MAX_HOURS} hours long.")
        return rec.kind, rec.mime
    if text and head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "document", "text/plain"
    raise Unreadable(
        "This file can't be read. Use JPEG, PNG, WebP, GIF or TIFF images, MP4, MOV, WebM, MKV, AVI, WMV or MPG video,"
        " MP3, M4A, WAV, FLAC, OGG, AAC or AIFF audio, PDF, Word (.docx), Markdown or text."
    )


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


STAMP = 600  # letters. A scan can carry this much real text, such as a signature stamp, and still need OCR


def _is_picture(page) -> bool:
    """Whether images cover enough of a PDF page to hold text, as on a scan."""
    width, height = page.get_size()
    covered, top, counted = 0.0, None, False
    for obj in page.get_objects(max_depth=4):
        if obj.level == 0:
            top, counted = obj, False
        if obj.type == pdfium.raw.FPDF_PAGEOBJ_IMAGE and not counted:
            # An image inside a form is measured before scaling, so take the form's own place on the page.
            left, bottom, right, upper = top.get_bounds()
            covered += max(0, min(right, width) - max(left, 0)) * max(0, min(upper, height) - max(bottom, 0))
            counted = True
    return covered > 0.15 * width * height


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
                letters = len(re.sub(r"\W", "", text))
                if letters < 40 or (letters < STAMP and _is_picture(page)):
                    long_side = max(page.get_size())
                    scan = page.render(scale=min(300 / 72, 5000 / long_side)).to_pil()
            if scan is not None:
                seen = _tesseract(scan)
                if len(seen) > len(text.strip()):
                    # Keep what only the text layer has, such as an e-signature stamp too small for the OCR.
                    flat = " ".join(seen.split()).lower()
                    extra = [t for t in text.split("\n") if t.strip() and " ".join(t.split()).lower() not in flat]
                    out.pages.append(Page(i + 1, "\n".join([seen, "", *extra]).strip(), True))
                    continue
            out.pages.append(Page(i + 1, text))
    finally:
        with _pdfium:
            pdf.close()
    return out


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def _word_text(el) -> str:
    """The text of a paragraph as Word shows it: with tracked insertions and form fields, without deletions."""
    if el.tag in (_W + "del", _W + "moveFrom", _FALLBACK):
        return ""
    if el.tag == _W + "t":
        return el.text or ""
    if el.tag in (_W + "tab", _W + "br", _W + "cr"):
        return " " if el.tag == _W + "tab" else "\n"
    if el.tag == _W + "noBreakHyphen":
        return "-"
    if el.tag == _W + "txbxContent":  # a text box inside the paragraph
        return "\n" + "\n".join(_word_text(p) for p in el) + "\n"
    return "".join(_word_text(child) for child in el if isinstance(child.tag, str) and child.tag != _W + "pPr")


def _word_cells(el, tag: str):
    """The rows of a table or the cells of a row, without those of tables inside it."""
    for child in el:
        if child.tag == _W + tag:
            if child.find(f"{_W}trPr/{_W}del") is None:
                yield child
        elif child.tag in (_W + "sdt", _W + "sdtContent", _W + "ins", _W + "customXml"):
            yield from _word_cells(child, tag)


def _word_blocks(parent, styles: dict[str, str]):
    """Paragraphs and tables in order, also inside content controls."""
    for el in parent:
        if el.tag == _W + "p":
            if t := _word_text(el).strip():
                style = el.find(f"{_W}pPr/{_W}pStyle")
                name = styles.get(style.get(_W + "val"), "") if style is not None else ""
                m = re.match(r"heading (\d)", name, re.I)
                yield f"{'#' * int(m[1])} {t}" if m else f"# {t}" if name.lower() == "title" else t
        elif el.tag == _W + "tbl":
            rows = []
            for row in _word_cells(el, "tr"):
                cells = [" ".join(" ".join(_word_blocks(cell, {})).split()) for cell in _word_cells(row, "tc")]
                rows.append(" | ".join(cells))
            yield "\n".join(rows)
        elif el.tag in (_W + "sdt", _W + "sdtContent", _W + "ins", _W + "customXml"):
            yield from _word_blocks(el, styles)


def read_docx(path: Path) -> Extracted:
    try:
        d = docx.Document(str(path))
        styles = {s.style_id: s.name or "" for s in d.styles}
        body = list(_word_blocks(d.element.body, styles))
        edges: list[str] = []
        for section in d.sections:
            for part in (section.first_page_header, section.header, section.first_page_footer, section.footer):
                if not part.is_linked_to_previous:
                    edges += [t for t in _word_blocks(part._element, styles) if t not in edges]
    except Exception as e:
        raise Unreadable("This Word file is damaged.") from e
    if edges:
        body += ["# Header and footer", *edges]
    return Extracted([Page(None, "\n\n".join(body))])


def read_text(path: Path) -> Extracted:
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16", "replace")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", "replace")  # what older Windows programs save
    return Extracted([Page(None, text)])


def read_recording(path: Path) -> Extracted:
    rec = media.probe(path)
    if not rec:
        raise Unreadable("This recording is damaged.")
    got = Extracted([], rec.width, rec.height, duration=rec.duration)
    got.spoken = media.listen(path) if rec.has_sound else []
    got.views = media.frames(path, rec.duration) if rec.kind == "video" else []
    for ch in got.spoken:
        ch.body = ch.body.replace("\0", "")
    got.pages = [Page(None, " ".join(ch.body for ch in got.spoken))] if got.spoken else []
    return got


def fingerprint(path: Path) -> str | None:
    """64 bits that stay almost the same when an image is resized, re-saved or slightly corrected (dHash).

    None for a nearly plain image: with so little detail, unrelated ones would look alike.
    """
    with Image.open(path) as im:
        small = ImageOps.exif_transpose(im).convert("L").resize((9, 8), Image.LANCZOS)
    px = small.tobytes()
    bits = "".join("1" if px[r * 9 + c] < px[r * 9 + c + 1] else "0" for r in range(8) for c in range(8))
    return bits if max(px) - min(px) >= 12 and 4 <= bits.count("1") <= 60 else None


def read(path: Path, kind: str, mime: str) -> Extracted:
    if kind in ("video", "audio"):
        return read_recording(path)
    how = read_image if kind == "image" else {"application/pdf": read_pdf, DOCX: read_docx}.get(mime, read_text)
    got = how(path)
    for p in got.pages:
        p.text = p.text.replace("\0", "")  # PostgreSQL can't store it
    return got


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
    elif mime.startswith("video/"):
        rec = media.probe(path)
        return bool(rec) and page == 0 and media.frame(path, rec.duration * 0.1, dest, size)
    elif mime.startswith("image/"):
        with Image.open(path) as src:
            im = ImageOps.exif_transpose(src)
            im = im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB")
    else:
        return False
    im.thumbnail((size, size))
    im.save(dest, "WEBP", quality=82)
    return True
