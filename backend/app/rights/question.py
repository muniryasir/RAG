"""Understands questions like "Can we use the bay photo in a TV ad in the UK next March?"."""

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

from ..access import visible
from ..auth import User
from .reading import _M, _MONTH, channels_in, dates, territories_in

_RIGHTS = re.compile(r"\b(?:allowed|permitted|permission|cleared|clearance|rights?|licen[cs]ed?|licen[cs]es|expir\w+|run out)\b", re.I)
_MAY = re.compile(r"\b(?:can|could|may|might|should|are|is|am|does|do)\s+(?:we|i|they|it|this|that|these|the|our|client)\b", re.I)
_USE = re.compile(r"\b(?:use[ds]?|using|run|put|publish|post|print|feature|air|broadcast|advertise|go)\b", re.I)
# These ask about something else that a contract says. The normal search answers them.
_OTHER = re.compile(
    r"\b(?:fees?|costs?|prices?|paid|pay|much|who|whose|number|reference|crop\w*|edit\w*|alter\w*|retouch\w*|credits?|signed|sign|many)\b",
    re.I,
)
_SMALL = {"the", "and", "with", "from", "for", "our", "can", "you", "use", "photo", "photos", "picture", "pictures", "image", "images",
          "shot",
          "over", "below", "still", "are", "new", "client", "file", "any", "all", "not", "ads", "how", "what", "when"}  # fmt: skip


@dataclass
class Use:
    channels: list[str]
    territory: str | None
    start: date
    end: date
    dated: bool  # whether the question named a time


def about_rights(q: str) -> bool:
    if _OTHER.search(q):
        return False
    return bool(_RIGHTS.search(q) or (_MAY.search(q) and (_USE.search(q) or channels_in(q))))


def when(q: str, today: date) -> tuple[date, date] | None:
    if found := dates(q):
        return min(found), max(found)
    if m := re.search(rf"\b({_M})\.?(?:\s+(\d{{4}}))?\b", q, re.I):
        # "may" is a month only when it isn't a verb: "in May", "next May", "May 2027".
        verb = m[1].lower() == "may" and not m[2] and not re.search(r"\b(?:in|next|this|during|by|until|from|of)\s+may\b", q, re.I)
        if not verb:
            month = _MONTH[m[1].lower()]
            year = int(m[2]) if m[2] else today.year + (month < today.month)
            return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
    if re.search(r"\bnext year\b", q, re.I):
        return date(today.year + 1, 1, 1), date(today.year + 1, 12, 31)
    if m := re.search(r"\b(?:in|during|throughout)\s+(20\d\d)\b", q):
        return date(int(m[1]), 1, 1), date(int(m[1]), 12, 31)
    if re.search(r"\bnext month\b", q, re.I):
        first = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
        return first, first.replace(day=calendar.monthrange(first.year, first.month)[1])
    if re.search(r"\btomorrow\b", q, re.I):
        return today + timedelta(days=1), today + timedelta(days=1)
    return None


def use(q: str, today: date | None = None) -> Use:
    today = today or date.today()
    span = when(q, today)
    places = territories_in(re.sub(r"\bus\b", " ", q))  # "us" is a person, "US" a country
    if re.search(r"\bUS\b", q):
        places.append("United States")
    return Use(sorted(channels_in(q)), places[0] if places else None, *(span or (today, today)), span is not None)


def images_named(c, user: User, q: str, client_id: UUID | None) -> list[dict]:
    """The images a question means: by title or file name, or else by tag. Empty when it could mean many."""
    words = {_stem(w) for w in re.findall(r"[a-z0-9]{3,}", q.lower())}
    see, p = visible(user)
    rows = c.execute(
        f"SELECT a.id, a.title, a.filename, a.tags, cl.name AS client FROM assets a JOIN clients cl ON cl.id = a.client_id"
        f" WHERE a.kind = 'image' AND a.status = 'ready' AND {see} AND (%(cl)s::uuid IS NULL OR a.client_id = %(cl)s)",
        {"cl": client_id, **p},
    ).fetchall()

    def split(text: str) -> set[str]:
        return {_stem(w) for w in re.findall(r"[a-z0-9]{3,}", text.lower())}

    scored = []
    for r in rows:
        title = split(r["title"])
        hit = (title - _SMALL) & words
        if r["filename"].lower() in q.lower() or re.search(rf"\b{re.escape(r['title'].lower())}\b", q.lower()):
            scored.append((10.0 + len(title), r))
        elif hit:
            scored.append((len(title & words) + len(hit) / len(title) / 10, r))
        elif hit := (split(" ".join(r["tags"])) - _SMALL) & words:
            scored.append((len(hit) / 100, r))
    if not scored:
        return []
    best = max(s for s, _ in scored)
    out = sorted((r for s, r in scored if s >= best - 0.0001), key=lambda r: r["title"])
    return out if len(out) <= 4 else []


def _stem(w: str) -> str:
    return w[:-1] if w.endswith("s") and not w.endswith("ss") and len(w) > 3 else w
