"""Splits text into passages along its own structure: headings and numbered clauses first, then paragraphs.

A contract clause that stays whole can be quoted and cited as "4. Territory", which a fixed-size cut would break.
"""

import re
from dataclasses import dataclass

TARGET, MOST = 170, 240  # words
_MD = re.compile(r"^#{1,6}\s+(.+?)\s*#*$")
_CLAUSE = re.compile(r"^(\d{1,2}(?:\.\d{1,2})*)[.)]?\s+([A-Z].*)$")
_SUBCLAUSE = re.compile(r"^\d{1,2}\.\d{1,2}")


@dataclass
class Page:
    number: int | None
    text: str
    ocr: bool = False


@dataclass
class Chunk:
    page: int | None
    heading: str | None
    body: str
    at: float | None = None  # seconds, in a recording


def _heading(line: str, before: str, after: str) -> str | None:
    """The heading text if this line is one, judged with the lines around it."""
    if m := _MD.match(line):
        return m[1]
    words = line.split()
    if len(words) > 9 or line.endswith((".", ",", ";", ":")):
        return None
    if _CLAUSE.match(line):
        return line
    letters = [ch for ch in line if ch.isalpha()]
    if len(letters) < 4:
        return None
    if all(ch.isupper() for ch in letters):
        return line
    # A short line between a finished sentence and running text, as in "Logo" or "Our voice".
    finished = not before or len(words) == 1 or before.endswith((".", "!", "?", ":"))
    plain = line[0].isupper() and len(words) <= 5 and not re.search(r"[|\d]", line)
    return line if finished and plain and len(after.split()) >= 7 else None


def _split_long(text: str) -> list[str]:
    """Cuts an over-long paragraph between sentences, or between words if a sentence is enormous."""
    pieces: list[str] = []
    for s in re.split(r"(?<=[.!?;])\s+|\n", text):
        words = s.split()
        pieces += [" ".join(words[i : i + TARGET]) for i in range(0, len(words), TARGET)]
    out: list[str] = []
    for p in pieces:
        if out and len(out[-1].split()) + len(p.split()) <= TARGET:
            out[-1] += " " + p
        else:
            out.append(p)
    return out


class _Splitter:
    def __init__(self) -> None:
        self.out: list[Chunk] = []
        self.heading: str | None = None
        self.used = True  # False while a heading has no text under it, so a bare title isn't lost
        self.page: int | None = None
        self.buf: list[str] = []
        self.words = 0
        self.para: list[str] = []

    def flush(self) -> None:
        if body := "\n\n".join(self.buf).strip():
            self.out.append(Chunk(self.page, self.heading, body))
            self.used = True
        self.buf, self.words = [], 0

    def end_paragraph(self) -> None:
        text, self.para = "\n".join(self.para).strip(), []
        for piece in _split_long(text) if len(text.split()) > MOST else [text] if text else []:
            n = len(piece.split())
            if self.buf and self.words + n > MOST:
                self.flush()
            self.buf.append(piece)
            self.words += n
            if self.words >= TARGET:
                self.flush()

    def start(self, heading: str) -> None:
        self.end_paragraph()
        self.flush()
        if not self.used and self.heading:
            self.buf.append(self.heading)
        self.heading, self.used = heading, False

    def read(self, page: Page) -> None:
        self.page = page.number
        lines = [raw.strip() for raw in page.text.split("\n")]
        full = [i for i, line in enumerate(lines) if line]
        near = {i: (lines[full[k - 1]] if k else "", lines[full[k + 1]] if k + 1 < len(full) else "") for k, i in enumerate(full)}
        for i, line in enumerate(lines):
            if not line:
                self.end_paragraph()
            elif h := _heading(line, *near[i]):
                self.start(h)
            else:
                if _SUBCLAUSE.match(line):
                    self.end_paragraph()  # "4.2 ..." starts a new paragraph inside clause 4
                self.para.append(line)
        self.end_paragraph()
        self.flush()


def split(pages: list[Page]) -> list[Chunk]:
    s = _Splitter()
    for page in pages:
        s.read(page)
    if not s.used and s.heading:
        s.out.append(Chunk(s.page, None, s.heading))
    return s.out
