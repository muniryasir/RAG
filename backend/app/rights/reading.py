"""Reads usage rights out of a contract: who may use what, where, until when.

Works on the same clause-sized passages as the search, and keeps the exact words behind every value. The result is
a draft. Contracts are written in too many ways for rules (or a language model) to be trusted alone, so a person
confirms it before anything is shown as cleared.
"""

import calendar
import re
from dataclasses import dataclass, field
from datetime import date

CHANNELS = {
    "website": "Website",
    "social": "Social media",
    "email": "Email",
    "online_ads": "Online ads and video",
    "print": "Print",
    "packaging": "Packaging",
    "outdoor": "Billboards and posters",
    "tv": "Television",
    "cinema": "Cinema",
    "radio": "Radio",
    "editorial": "Editorial",
}
_WORDS = {
    "website": r"web ?sites?|web|online|property listings?|portals?|blog|landing pages?",
    "social": r"social(?: media)?(?: channels?| pages?)?|instagram|facebook|tiktok|linkedin|reels?",
    "email": r"e-?mails?|newsletters?",
    "online_ads": r"online (?:ads?|advertis\w+|video)|digital (?:ads?|advertis\w+)|paid social|display ads?|banner ads?|pre-?rolls?",
    "print": r"print(?:ed)?|brochures?|magazines?|newspapers?|leaflets?|flyers?|catalogues?",
    "packaging": r"packag\w+|packs?|labels?|cartons?",
    "outdoor": r"out-of-home|ooh|billboards?|posters?|bus sides?|outdoor|stations?|transit|hoardings?",
    "tv": r"tv|television|broadcast\w*",
    "cinema": r"cinemas?",
    "radio": r"radio",
    "editorial": r"editorial(?: use)?|articles?",
}
_CHANNEL = {k: re.compile(rf"\b(?:{v})\b", re.I) for k, v in _WORDS.items()}
_ALL_MEDIA = re.compile(r"\ball (?:forms of )?media\b|\bany (?:and all )?media\b", re.I)
_ADVERTISING = re.compile(r"\b(?:any )?(?:advertising|advertisements?|adverts?)\b", re.I)
ADVERTISING = ("online_ads", "outdoor", "tv", "cinema", "radio")

_MONTH = {m.lower(): i for i, m in enumerate(calendar.month_name) if m} | {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
_M = "|".join(sorted(_MONTH, key=len, reverse=True))
_DATE = re.compile(
    rf"\b(?:(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_M})\.?,?\s+(\d{{4}})|({_M})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})|(\d{{4}})-(\d\d)-(\d\d))\b",
    re.I,
)
_PERPETUAL = re.compile(r"\bperpetual|\bin perpetuity\b|\bno (?:end|expiry) date\b|\bunlimited (?:in )?(?:time|duration|period)\b", re.I)
_NO = re.compile(r"\bnot\b(?! limited| only)|\bno\b|\bnever\b|\bexclud\w+|\bexcept\b|\bprohibited\b|\bother than\b|\bwithout\b", re.I)
_MAYBE = re.compile(
    r"\bfurther fee\b|\badditional fee\b|\bextra fee\b|\bfor a further\b|\bmay be added\b"
    r"|\bprior (?:written )?(?:consent|approval)\b|\bseparate(?:ly)? (?:written )?(?:licen[cs]e|agree)",
    re.I,
)
_ONLY = re.compile(r"\bonly\b|\bsolely\b|\bexclusively for\b", re.I)
_TERRITORY = {
    "Worldwide": r"world ?wide|the world|all territories|globally|universe",
    "United Kingdom": r"united kingdom|u\.?k\.?|great britain|britain",
    "Ireland": r"(?<!northern )ireland",
    "European Union": r"european union|e\.?u\.?(?=\W|$)",
    "Europe": r"europe",
    "United States": r"united states(?: of america)?|u\.?s\.?a\.?",
    "Canada": r"canada",
    "Germany": r"germany",
    "France": r"france",
    "Spain": r"spain",
    "Italy": r"italy",
    "Netherlands": r"(?:the )?netherlands",
    "Australia": r"australia",
    "India": r"india",
    "Pakistan": r"pakistan",
    "United Arab Emirates": r"united arab emirates|u\.?a\.?e\.?",
}
_PLACE = {k: re.compile(rf"\b(?:{v})", re.I) for k, v in _TERRITORY.items()}
_EU = {"Ireland", "Germany", "France", "Spain", "Italy", "Netherlands"}
_ABOUT = re.compile(r"\b(?:licen[cs]e|licen[cs]or|licen[cs]ee|usage rights|release|buyout|permission|permitted (?:use|media))\b", re.I)


@dataclass
class Reading:
    kind: str = "licence"  # or "release": the consent of an owner or a model, not of the photographer
    licensor: str | None = None
    starts: date | None = None
    ends: date | None = None
    perpetual: bool = False
    exclusive: bool | None = None
    credit: str | None = None
    channels: dict[str, str] = field(default_factory=dict)  # channel: "yes", "no" or "ask"
    territories: list[str] = field(default_factory=list)
    restrictions: str = ""
    evidence: dict[str, dict] = field(default_factory=dict)  # field: {"page", "heading", "quote"}


def dates(text: str) -> list[date]:
    out = []
    for m in _DATE.finditer(text):
        try:
            if m[1]:
                out.append(date(int(m[3]), _MONTH[m[2].lower()], int(m[1])))
            elif m[4]:
                out.append(date(int(m[6]), _MONTH[m[4].lower()], int(m[5])))
            else:
                out.append(date(int(m[7]), int(m[8]), int(m[9])))
        except ValueError:
            pass
    return out


def channels_in(text: str) -> set[str]:
    return {k for k, rx in _CHANNEL.items() if rx.search(text)}


def territories_in(text: str) -> list[str]:
    return [k for k, rx in _PLACE.items() if rx.search(text)]


def covers(territories: list[str], wanted: str) -> bool:
    have = set(territories)
    return (
        "Worldwide" in have
        or wanted in have
        or (wanted in _EU and bool(have & {"European Union", "Europe"}))
        or (wanted == "United Kingdom" and "Europe" in have)
    )


def is_contract(title: str, passages: list[dict]) -> bool:
    """Whether a document looks like something that grants usage rights."""
    text = " ".join([title, *(f"{p['heading'] or ''} {p['body']}" for p in passages)])
    terms = {m[0].lower() for m in _ABOUT.finditer(text)}
    headings = " ".join(p["heading"] or "" for p in passages).lower()
    clauses = sum(
        w in headings for w in ("term", "territory", "permitted", "licen", "rights", "restriction", "credit", "exclusiv", "buyout")
    )
    return len(terms) >= 1 and clauses >= 2


def _sentences(body: str) -> list[str]:
    flat = re.sub(r"\n\s*\n", "\n", body)
    parts = re.split(r"(?<!\b[A-Z]\.)(?<=[.;])\s+(?=[A-Z\d(\"“])|\n(?=\d+\.\d)", flat)
    return [" ".join(p.split()) for p in parts if p.strip() and not p.strip().startswith("Signed")]


_BUT = re.compile(r",?\s*\b(?:but not|but excluding|except(?: for)?|excluding|other than|not including|with the exception of)\b", re.I)


def _parts(body: str) -> list[tuple[str, str]]:
    """(part, whole sentence). "All media except television" grants in its first part and denies in its second."""
    out = []
    for s in _sentences(body):
        m = _BUT.search(s)
        if m and m.start() > 8 and not _NO.search(s[: m.start()]):
            out += [(s[: m.start()], s), ("Not included: " + s[m.end() :].strip(), s)]
        else:
            out.append((s, s))
    return out


def _name(title: str, passages: list[dict]) -> str | None:
    head = " ".join(p["body"] for p in passages[:2])
    head = " ".join(head.split())
    for rx in (
        r"Licensor:\s*(.+?)(?:\.\s|,|$)",
        r"between\s+(.+?)\s*\((?:the )?[“\"']?(?:Licensor|Photographer|Owner|Library|Agency|Artist)",
    ):
        if m := re.search(rx, head, re.I):
            return m[1].strip(" .")[:120]
    signed = " ".join(p["body"] for p in passages[-1:])
    m = re.search(r"Signed(?: for the Licensor)?:\s*((?:[A-Z]\.\s*)*[^,.\n]+)", signed)
    return m[1].strip()[:120] if m else None


def read(title: str, passages: list[dict]) -> Reading:
    """`passages` are {"page", "heading", "body"} in document order."""
    r = Reading()
    everything = f"{title} " + " ".join(p["body"] for p in passages)
    if re.search(r"\b(?:property|model|location|talent) release\b", everything, re.I):
        r.kind = "release"

    def keep(name: str, p: dict, quote: str) -> None:
        r.evidence.setdefault(name, {"page": p["page"], "heading": p["heading"], "quote": quote[:400]})

    r.licensor = _name(title, passages)
    yes: set[str] = set()
    no: set[str] = set()
    ask: set[str] = set()
    all_media = only = False
    limits: list[str] = []
    for p in passages:
        heading = (p["heading"] or "").lower()
        about_term = re.search(r"\bterm\b|duration|period|validity", heading)
        about_place = re.search(r"territor|region|where", heading)
        about_use = re.search(r"media|use\b|usage|rights|licen|buyout|permi|grant|broadcast|out-of-home|scope|restrict|channel", heading)
        denies = re.search(r"\bnot permitted|prohibit|restrict|exclu(?:ded|sions)", heading)
        for s, whole in _parts(p["body"]):
            found = dates(s)
            if about_term or re.search(r"\b(?:term|valid|starts?|expires?|ends?)\b", s, re.I):
                if found and (about_term or len(found) == 2):
                    if not r.ends and (len(found) >= 2 or re.search(r"\b(?:until|ends?|expires?|to)\b", s, re.I)):
                        r.ends = found[-1] if len(found) >= 2 else found[0]
                        r.starts = found[0] if len(found) >= 2 else r.starts
                        keep("term", p, whole)
                    elif not r.starts and re.search(r"\b(?:from|starts?|begins?)\b", s, re.I):
                        r.starts = found[0]
                        keep("term", p, whole)
            if _PERPETUAL.search(s) and not _NO.search(s):
                r.perpetual = True
                keep("term", p, whole)
            if places := territories_in(s):
                grants = about_place or ("Worldwide" in places and re.search(r"licen[cs]e|right|use", s, re.I))
                if grants and not r.territories:
                    r.territories = places
                    keep("territories", p, " ".join(p["body"].split()))  # the whole clause: exceptions often follow
            if "credit" in s.lower() and not r.credit and (m := re.search(r"[“\"']([^”\"']{3,120})[”\"']", s)):
                r.credit = m[1]
                keep("credit", p, whole)
            if m := re.search(r"\b(non-?exclusive|exclusive)\b", s, re.I):
                if r.exclusive is None and re.search(r"licen[cs]e", s, re.I):
                    r.exclusive = not m[1].lower().startswith("non")
                    keep("exclusive", p, whole)
            if not about_use:
                continue
            named = channels_in(s)
            # "Not in advertising" covers every kind, unless the sentence lists the kinds it means.
            if _ADVERTISING.search(s) and not named & {*ADVERTISING, "print"}:
                named |= set(ADVERTISING)
            negative = bool(_NO.search(s))
            # "must not be used to advertise alcohol" limits the message, not the channel.
            topic = re.search(r"\badvertise (?!the\b)[a-z]+|\bsuggests?\b", s, re.I)
            if named and _MAYBE.search(s):
                ask |= named - no
                for c in named:
                    keep(f"channel:{c}", p, whole)
            elif negative or denies:
                if topic:
                    named = {c for c in named if _CHANNEL[c].search(s[: topic.start()])}
                limits.append(whole)
                for c in named:
                    no.add(c)
                    r.evidence[f"channel:{c}"] = {"page": p["page"], "heading": p["heading"], "quote": whole[:400]}
            else:
                if _ALL_MEDIA.search(s):
                    all_media = True
                    keep("channels", p, whole)
                if _ONLY.search(s):
                    only = True
                if named:
                    yes |= named
                    keep("channels", p, whole)
                    for c in named:
                        keep(f"channel:{c}", p, whole)
    for c in CHANNELS:
        if c in no:
            r.channels[c] = "no"
        elif c in ask:
            r.channels[c] = "ask"
        elif all_media:
            r.channels[c] = "yes"
        elif c in yes:
            r.channels[c] = "yes"
        elif yes or only:
            r.channels[c] = "no"  # what a licence doesn't grant stays with the licensor
        else:
            r.channels[c] = "ask"
    r.restrictions = "\n".join(dict.fromkeys(limits))[:2000]
    return r
