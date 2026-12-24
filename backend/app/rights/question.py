"""Understands questions like "Can we use the bay photo in a TV ad in the UK next March?".

Every word that matters has to be understood. What is left over is handed on as `unclear`, and the answer then can't be
a yes: "on T-shirts" or "until next summer" must never be dropped without a word.
"""

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from ..access import visible
from ..auth import User
from ..search import Filters
from . import places
from .reading import _CHANNEL, _DATE, _M, _MONTH, channels_in, dates

_RIGHTS = re.compile(r"\b(?:allowed|permitted|permission|cleared|clearance|rights?|licen[cs]ed?|licen[cs]es|expir\w+|run out)\b", re.I)
_MAY = re.compile(r"\b(?:can|could|may|might|should|are|is|am|does|do)\s+(?:we|i|they|it|this|that|these|the|our|client)\b", re.I)
_USE = re.compile(r"\b(?:use[ds]?|using|run|put|publish|post|print|feature|air|broadcast|advertise|go)\b", re.I)
_NAMED_MAY = re.compile(
    r"\b(?:can|could|may|might|should)\s+\S+(?:\s+\S+){0,3}\s+(?:use|run|put|publish|post|print|feature|air|broadcast)\b", re.I
)
# These ask about something else that a contract says. The normal search answers them.
_OTHER = re.compile(
    r"\b(?:fees?|costs?|prices?|paid|pay|much|who|whose|number|reference|crop\w*|edit\w*|alter\w*|retouch\w*|credits?"
    r"|signed|sign|many|share|brief)\b",
    re.I,
)
_PICTURE = re.compile(r"\b(?:photo\w*|pictures?|images?|shots?|stills?|visuals?|licen[cs]es?|rights)\b", re.I)
# Words that carry no condition. Anything else that isn't recognised makes the answer more careful.
_PLAIN = set(
    """a about air allowed also am an and any are as
    at be been broadcast by campaign campaign's campaigns can channel channels clearance cleared client client's
    clients company corporate could cover did do does ending ends expire expired expires expiring feature featured
    file files find for from front go going has have hello help hey hi how i if image images in into is it its just
    know launch let licence licences license licensed licenses long look may me media might my need of ok okay on once
    one ones or our own page pages permission permitted photo photograph photographs photos picture pictures please
    post posting posts print printed publish published publishing put ran right rights run running shall she shot
    shots should show showing shown social spot start starting still stills tell thanks that the their them then there
    these they this those till time to today tomorrow until up us use used uses using valid visual visuals want was we
    what when where whether which will with would yes you your
    new homepage currently now right good safe fine next already again actually really still go live thank hoping planning plan
    team agency brand client-approved approved put up set ready happy cool alright""".split()
)
_ADS = re.compile(r"\b(?:ads?|advert\w*|sponsored|boost\w*|paid|promoted)\b", re.I)
_SMALL = {"the", "and", "with", "from", "for", "our", "can", "you", "use", "photo", "photos", "picture", "pictures", "image", "images",
          "shot", "over", "below", "still", "are", "new", "client", "file", "any", "all", "not", "ads", "how", "what", "when"}  # fmt: skip


@dataclass
class Use:
    channels: list[str]
    territories: list[str]
    start: date
    end: date
    dated: bool  # whether the question named a time
    left: str = ""  # the question without the parts that were understood


@dataclass
class Named:
    images: list[dict] = field(default_factory=list)
    words: set[str] = field(default_factory=set)  # of the question, that these images explain


def about_rights(q: str) -> bool:
    if _OTHER.search(q):
        return False
    if _RIGHTS.search(q) or (_MAY.search(q) and (_USE.search(q) or channels_in(q))):
        return True
    return bool(_NAMED_MAY.search(q) and _PICTURE.search(q))  # "Can Skerrow use the bay photo in its newsletter?"


def _month(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


_ONE_MONTH = rf"({_M})\.?(?:\s+(\d{{4}}))?"
_UNTIL = r"(?:until|till|through|up to|to the end of|by the end of)"


_OPEN = re.compile(
    rf"\b(?:from|since|start(?:s|ing)?|beginning|commencing|after|as of)\s+"
    rf"(?:(?:in|on|from|the)\s+)*(?:(?:early|mid|late|next)\s+)?(?:\d|(?:{_M})\b|next\b)"
    r"|\bonwards?\b",
    re.I,
)


def when(q: str, today: date) -> tuple[tuple[date, date] | None, str]:
    """((first day, last day) or None, the question without the words that say so)."""

    def ahead(name: str, year: str | None) -> tuple[date, date]:
        month = _MONTH[name.lower()]
        return _month(int(year) if year else today.year + (month < today.month), month)

    if found := dates(q):
        rest = _DATE.sub(" ", q)
        if len(found) == 1 and re.search(rf"\b{_UNTIL}\s+(?:the\s+)?{_DATE.pattern}", q, re.I):
            return (min(today, found[0]), found[0]), rest
        return (min(found), max(found)), rest
    if m := re.search(rf"\b{_ONE_MONTH}\s*(?:to|until|till|through|and|-|–)\s*{_ONE_MONTH}\b", q, re.I):
        a, b = ahead(m[1], m[2] or m[4]), ahead(m[3], m[4])
        if a[0] > b[1]:
            b = _month(b[0].year + 1, b[0].month)
        return (a[0], b[1]), q.replace(m[0], " ")
    if m := re.search(rf"\b(?:(in|next|this|during|by|from|of|{_UNTIL})\s+)?{_ONE_MONTH}\b", q, re.I):
        # "may" is a month only when it isn't a verb: "in May", "next May", "May 2027".
        if m[2].lower() != "may" or m[1] or m[3]:
            a, b = ahead(m[2], m[3])
            first = today if m[1] and re.fullmatch(_UNTIL + "|by", m[1], re.I) else a
            return (min(first, b), b), q.replace(m[0], " ")
    if m := re.search(rf"\b{_UNTIL}\s+(20\d\d)\b", q, re.I):
        return (today, date(int(m[1]), 12, 31)), q.replace(m[0], " ")
    if m := re.search(r"\b(?:in|during|throughout|for)\s+(20\d\d)\b", q):
        return (date(int(m[1]), 1, 1), date(int(m[1]), 12, 31)), q.replace(m[0], " ")
    if m := re.search(r"\bnext year\b", q, re.I):
        return (date(today.year + 1, 1, 1), date(today.year + 1, 12, 31)), q.replace(m[0], " ")
    if m := re.search(r"\bnext month\b", q, re.I):
        return _month(today.year + (today.month == 12), today.month % 12 + 1), q.replace(m[0], " ")
    if m := re.search(r"\btomorrow\b", q, re.I):
        return (today + timedelta(days=1),) * 2, q.replace(m[0], " ")
    return None, q


def use(q: str, today: date | None = None) -> Use:
    today = today or date.today()
    span, rest = when(q, today)
    # "from January" says when it starts and not when it ends, so one month of it can't stand for the whole.
    if (
        span
        and (m := _OPEN.search(q))
        and not re.search(rf"\b{_UNTIL}\b|\bto\b\s+(?:\d|(?:{_M})\b)", q[m.end() :], re.I)
        and len(dates(q)) < 2
    ):
        rest += " (no last day)"
    channels = channels_in(rest)
    if _ADS.search(rest) and "social" in channels:
        channels |= {"online_ads"}  # an Instagram ad is advertising, whatever organic posts may do
    if _ADS.search(rest) and channels:
        rest = _ADS.sub(" ", rest)
    channels = sorted(channels)
    where = places.find(rest)
    for rx in _CHANNEL.values():
        rest = rx.sub(" ", rest)
    return Use(channels, where, *(span or (today, today)), span is not None, places.strip(rest))


def _words(text: str) -> set[str]:
    return {_stem(w) for w in re.findall(r"[^\W_]{3,}", text.lower())}


def unclear(u: Use, known: set[str]) -> str:
    """The words of the question that nothing explained, as they were written."""
    out = []
    for w in re.findall(r"[^\W_][\w'’-]*", u.left):
        plain = w.lower().replace("’", "'")
        parts = _words(w)
        if plain in _PLAIN or re.sub(r"'s$", "", plain) in _PLAIN or plain in known or (parts and parts <= known):
            continue
        out.append(w)
    return " ".join(dict.fromkeys(out))[:120]


def images(c, user: User, filters: Filters) -> list[dict]:
    see, p = visible(user)
    more, extra = filters.sql()
    return c.execute(
        f"SELECT a.id, a.title, a.filename, a.tags, cl.name AS client FROM assets a JOIN clients cl ON cl.id = a.client_id"
        f" WHERE a.kind IN ('image', 'video') AND a.status = 'ready' AND {see}{more} ORDER BY a.title",
        p | extra,
    ).fetchall()


def images_named(c, user: User, q: str, filters: Filters) -> Named:
    """The images a question means: by file name or title, or else by tag. Empty when it could mean many."""
    words = _words(q)
    rows = images(c, user, filters)
    asks_for_picture = bool(_PICTURE.search(q))
    full, part, tagged = [], [], []
    for r in rows:
        telling = _words(r["title"]) - _SMALL
        hit = telling & words
        if r["filename"].lower() in q.lower():
            full.append((99, _words(r["filename"]) | hit, r))
        elif hit and hit == telling:
            full.append((len(_words(r["title"]) & words), _words(r["title"]) & words, r))
        elif hit and (asks_for_picture or channels_in(q)):
            part.append((len(hit), hit, r))
        elif asks_for_picture and (hit := (_words(" ".join(r["tags"])) - _SMALL) & words):
            tagged.append((len(hit), hit, r))
    out = Named()
    # Best matches first. A weaker one only joins when it explains a word that the better ones left open.
    for matches in (full, part) if full or part else (tagged,):
        while matches := [x for x in matches if x[1] - out.words]:
            best = max(matches, key=lambda x: x[0])
            top = [x for x in matches if x[0] == best[0] and x[1] == best[1]]
            out.images += [r for _, _, r in top]
            out.words |= best[1]
    return out if len(out.images) <= 4 else Named()


def _stem(w: str) -> str:
    return w[:-1] if w.endswith("s") and not w.endswith("ss") and len(w) > 3 else w
