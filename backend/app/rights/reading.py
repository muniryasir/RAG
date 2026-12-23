"""Reads usage rights out of a contract: who may use what, where, until when.

Works on the same clause-sized passages as the search, and keeps the exact words behind every value. The result is
a draft. Contracts are written in too many ways for rules (or a language model) to be trusted alone, so a person
confirms it before anything is shown as cleared.
"""

import calendar
import re
from dataclasses import dataclass, field
from datetime import date

from . import places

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
    "website": r"web ?sites?|web|online(?!,? (?:ads?|advert|advertis\w+|video))|property listings?|portals?|blog|landing pages?",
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
_NO = re.compile(
    r"\bnot\b(?! limited| only)|\b(?:can|must|may|shall|will|do|does|is|are)n['’]t\b|\bcannot\b|\bno\b|\bnever\b|\bneither\b|\bnor\b"
    r"|\bexclud\w+|\bexcept\w*|\bprohibit\w*|\bforbid\w*|\bforbidden\b|\bother than\b|\bwithout\b(?! (?:\w+ )?limit)|\brefrain\w*|\bbarred\b|\bbanned\b"
    r"|\breserve[sd]?\b|\bretain\w*|\bremains? (?:with|the property)|\bwithh[eo]ld\w*|\bsave (?:for|that)\b|\bapart from\b|\bunavailable\b"
    r"|\boutside (?:the scope|this)|\bomitted\b|\bceases?\b|\bend(?:s|ed)? immediately",
    re.I,
)
_MAYBE = re.compile(
    r"\b(?:further|additional|extra|separate|new|supplementary|another)\w* (?:\w+ )?(?:fees?|payments?|licen[cs]es?|agreements?|permission|terms?|charges?)\b"
    r"|\bfor a further\b|\bmay be (?:added|agreed|negotiated)\b|\bcan be added\b|\b(?:on|upon) (?:request|application|payment)\b|\bsubject to\b"
    r"|\bprior\b|\b(?:with|without|requires?|needs?|obtain\w*|written|after|seek\w*) (?:\w+ ){0,3}(?:consent|approval|permission)\b|\bmust be agreed\b|\bto be agreed\b|\bby (?:agreement|arrangement)\b|\bunless\b|\bprovided that\b"
    r"|\bonly (?:if|after|when|once|with)\b|\bnegotia\w+|\bquot(?:e|ed|ation)\b|\boption(?:al|s)?\b|\bask\b|\bpending\b",
    re.I,
)
# A use is granted only by words that grant it, or by a plain list under a heading such as "Permitted use".
_GRANT = re.compile(
    r"\bmay (?:be used|use|publish|reproduce|display|appear|post|print)\b|\bcan (?:be used|use)\b|\bpermi(?:t|ts|tted|ssion)\b|\ballow(?:s|ed)?\b"
    r"|\bgrant\w*\b|\blicen[cs]e[sd]? (?:\w+ ){0,6}(?:to|for|covers?|includes?)\b|\b(?:covers?|includes?|including)\b|\bright to\b|\bis cleared for\b"
    r"|\bused? (?:on|in|for)\b|\breceives? a\b",
    re.I,
)
_GRANTING = re.compile(r"permitted|granted|licen[cs]e\b|licensed (?:use|media)|usage|\buse\b|\bmedia\b|buyout|scope|channels?", re.I)
_DENYING = re.compile(
    r"not permitted|prohibit|restrict|exclu(?:ded|sions?)\b|exceptions?|forbidden|limitations?|not (?:included|covered|allowed)", re.I
)
# What the photographer or library may do themselves isn't granted to anyone.
_ONLY = re.compile(r"\bonly\b|\bsolely\b|\bexclusively for\b", re.I)
_THEIRS = re.compile(
    r"^(?:\d[\d.]*\s+)?(?:the )?(?:photographer|licensor|library|artist|owner|author|illustrator|creator|studio|i|she|he)\s+(?:may|can|reserves?|retains?|keeps?)\b",
    re.I,
)
_FILE = re.compile(r"[\w-]+\.(?:jpe?g|png|tiff?|webp|gif|mp4|mov)\b", re.I)
_CHANGED = re.compile(
    r"\b(?:was|were|is|are|has been|have been)(?: hereby)? (?:terminated|cancel+ed|revoked|withdrawn|replaced|superseded|amended|varied)\b",
    re.I,
)
# "is not a breach" allows rather than forbids, and "must be removed" is about afterwards. Neither says what may be used.
_NEITHER = re.compile(
    r"\bnot (?:be )?(?:(?:a|an|in|deemed|considered|regarded as) )*(?:breach|infring|violat|prevent|affect)\w*|\b(?:remov\w+ from|take\w* down|deleted from)\b",
    re.I,
)
_LATER = re.compile(
    r"[,;(]?\s*\b(?:renew\w*|extend\w*|extension|option\w*|with an? (?:right|option)|thereafter|and may be)\b.*", re.I | re.S
)
_FOREVER_NOT = re.compile(
    r"credit|confiden|moral|warrant|indemn|copyright|\bbuy\b|purchase|\boption|\bmay\b (?!use)|archiv|portfolio", re.I
)
_ABOUT = re.compile(
    r"\b(?:licen[cs]e|licen[cs]or|licen[cs]ee|usage rights|release|consent form|buyout|permission|permitted (?:use|media))\b", re.I
)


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
    excluded: list[str] = field(default_factory=list)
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


def is_contract(title: str, passages: list[dict]) -> bool:
    """Whether a document looks like something that grants usage rights."""
    text = " ".join([title, *(f"{p['heading'] or ''} {p['body']}" for p in passages)])
    terms = {m[0].lower() for m in _ABOUT.finditer(text)}
    headings = " ".join(p["heading"] or "" for p in passages).lower()
    clauses = sum(
        w in headings
        for w in ("term", "territory", "permitted", "licen", "rights", "restriction", "credit", "exclusiv", "buyout", "use", "privacy")
    )
    return len(terms) >= 1 and clauses >= 2


def sentences(body: str) -> list[str]:
    flat = re.sub(r"\n\s*\n", "\n", body)
    parts = re.split(r"(?<!\b[A-Z]\.)(?<=[.;])\s+(?=[A-Z\d(\"“])|\n(?=\d+\.\d)", flat)
    return [" ".join(p.split()) for p in parts if p.strip() and not p.strip().startswith("Signed")]


_BUT = re.compile(
    r",?\s*\b(?:but not(?! limited)|but excluding|except(?: for)?|excluding|other than|not including|with the exception of|save for|apart from|but no)\b",
    re.I,
)


def _parts(body: str) -> list[tuple[str, str]]:
    """(part, whole sentence). "All media except television" grants in its first part and denies in its second."""
    out = []
    for s in sentences(body):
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


def _kind(title: str, passages: list[dict]) -> str:
    """A release is the consent of an owner or a person shown. The title and opening say so, not a mention further down."""
    opening = f"{title}. " + " ".join(f"{p['heading'] or ''} {p['body']}" for p in passages[:2])[:500]
    licence = re.search(r"licen[cs]e (?:agreement|terms)|licen[cs]or|stock|photograph(?:y|er) (?:licen|agreement)|buyout", opening, re.I)
    consent = re.search(
        r"\b(?:property|model|location|talent|artwork|personal|image) release\b|\bconsent form\b|\brelease form\b|\b(?:model|parental) consent\b"
        r"|\bI (?:am the (?:owner|person|parent)|give|grant|consent|agree|hereby)\b",
        opening,
        re.I,
    )
    named = re.search(r"\brelease\b|\bconsent\b", title, re.I)
    return "release" if consent and (named or not licence) else "licence"


def _month_span(text: str) -> tuple[date, date] | None:
    """ "March 2026 until February 2027" runs from the first day of one month to the last day of the other."""
    m = re.search(rf"\b({_M})\.?\s+(\d{{4}})\s*(?:to|until|till|through|-|–)\s*({_M})\.?\s+(\d{{4}})\b", text, re.I)
    if not m:
        return None
    last = (int(m[4]), _MONTH[m[3].lower()])
    return date(int(m[2]), _MONTH[m[1].lower()], 1), date(*last, calendar.monthrange(*last)[1])


def _term(r: Reading, s: str, about: bool) -> bool:
    """Reads a start and an end from one sentence. True if it found something."""
    s = _LATER.sub("", s)  # an option to renew isn't part of the term
    found = dates(s)
    if len(found) >= 2 and not r.ends and (about or re.search(r"\b(?:term|licen[cs]e|permission|valid|runs?|from)\b", s, re.I)):
        if found[0] <= found[1]:
            r.starts, r.ends = found[0], found[1]
            return True
        return False
    if not found and not r.ends and about and (span := _month_span(s)) and span[0] <= span[1]:
        r.starts, r.ends = span
        return True
    if len(found) == 1 and (about or re.search(r"\b(?:licen[cs]e|permission|term|valid|consent)\b", s, re.I)):
        if not r.ends and re.search(r"\b(?:until|till|ends?|expir\w+|up to|no later than|through)\b", s, re.I):
            if not r.starts or r.starts <= found[0]:
                r.ends = found[0]
                return True
        elif not r.starts and re.search(r"\b(?:from|starts?|begins?|commenc\w+)\b", s, re.I) and (not r.ends or found[0] <= r.ends):
            r.starts = found[0]
            return True
    return False


def read(title: str, passages: list[dict]) -> Reading:
    """`passages` are {"page", "heading", "body"} in document order.

    When a sentence could be understood in two ways, the stricter one is taken: a wrong "no" costs a look at the
    contract, a wrong "yes" costs a claim.
    """
    r = Reading(kind=_kind(title, passages), licensor=_name(title, passages))

    def keep(name: str, p: dict, quote: str, replace: bool = False) -> None:
        if replace or name not in r.evidence:
            r.evidence[name] = {"page": p["page"], "heading": p["heading"], "quote": quote[:400]}

    yes: set[str] = set()
    no: set[str] = set()
    ask: set[str] = set()
    seen: set[str] = set()  # mentioned, but not in words that grant or refuse
    all_media = narrowed = False
    limits: list[str] = []
    doubt = ""  # set when the whole contract needs a person's judgement
    for p in passages:
        heading = p["heading"] or ""
        about_term = bool(re.search(r"\bterm\b|duration|period|validity|dates?\b", heading, re.I))
        about_place = bool(re.search(r"territor|region|where|countr", heading, re.I))
        denies = bool(_DENYING.search(heading))
        if len(re.findall(_FILE.pattern + r"[”\"')]*\s*[:–—]", p["body"], re.I)) > 1:
            doubt = "The contract gives different terms for different images. Check the terms of the image you want to use."
        if _CHANGED.search(p["body"]):
            doubt = "The contract says that something was ended, replaced or changed. Check what still applies."
        grants = bool(_GRANTING.search(heading)) and not denies
        for s, whole in _parts(p["body"]):
            if _term(r, s, about_term):
                keep("term", p, whole)
            if (
                _PERPETUAL.search(s)
                and not _NO.search(s.replace("no end date", "").replace("no expiry date", ""))
                and not _FOREVER_NOT.search(s)
            ):
                r.perpetual = True
                keep("term", p, whole)
            if "credit" in s.lower() and not r.credit and (m := re.search(r"[“\"']([^”\"']{3,120})[”\"']", s)):
                r.credit = m[1]
                keep("credit", p, whole)
            if r.exclusive is None and (m := re.search(r"\b(non-?exclusive|exclusive)\b", s, re.I)) and re.search(r"licen[cs]e", s, re.I):
                r.exclusive = not m[1].lower().startswith("non")
                keep("exclusive", p, whole)
            if _THEIRS.search(s) and not re.search(r"reserv|retain|keep", s, re.I):
                continue

            negative, maybe = bool(_NO.search(s)), bool(_MAYBE.search(s))
            found = places.find(s)
            if found and (about_place or re.search(r"licen[cs]|rights?\b|\buse|territor|permi", s, re.I)):
                clause = " ".join(p["body"].split())  # the whole clause: exceptions often follow
                if negative or maybe:  # "Ireland requires a further licence" leaves Ireland out for now
                    r.excluded += [x for x in found if x not in r.excluded and x != "Worldwide"]
                    keep("excluded", p, clause)
                elif about_place or _GRANT.search(s) or "Worldwide" in found:
                    if about_place or not r.territories:
                        r.territories += [x for x in found if x not in r.territories]
                        keep("territories", p, clause)

            if _NEITHER.search(s):
                continue
            named = channels_in(s)
            # "Not in advertising" covers every kind, unless the sentence lists the kinds it means.
            if _ADVERTISING.search(s) and not named & {*ADVERTISING, "print"}:
                named |= set(ADVERTISING)
            broad = bool(_ALL_MEDIA.search(s))
            if negative or denies:
                # "must not be used to advertise alcohol" limits the message, not the channel.
                topic = re.search(r"\badvertise (?!the\b)[a-z]+|\bsuggests?\b|\bpromot\w+ (?!the\b)[a-z]+", s, re.I)
                if topic:
                    named = {c for c in named if _CHANNEL[c].search(s[: topic.start()])}
                if named or (denies or grants) or re.search(r"\b(?:images?|photo\w*|pictures?|licen\w+|use[ds]?)\b", s, re.I):
                    limits.append(whole)
                target = ask if maybe and not denies else no
                target |= named
                for c in named:
                    keep(f"channel:{c}", p, whole, replace=True)
            elif maybe:
                ask |= named
                if named or broad:
                    limits.append(whole)
                for c in named:
                    keep(f"channel:{c}", p, whole, replace=c not in no)
            elif named or broad:
                if dates(s) and not about_term:
                    ask |= named  # "television until June": this use has its own dates
                    limits.append(whole)
                elif _GRANT.search(s) or (grants and not re.search(r"\bfee|£|\$|€|\binvoice", s)):
                    all_media |= broad
                    yes |= named
                    narrowed |= bool(_ONLY.search(s))
                    keep("channels", p, whole)
                    for c in named:
                        keep(f"channel:{c}", p, whole)
                else:
                    seen |= named
                    for c in named:
                        keep(f"channel:{c}", p, whole)
            elif _ONLY.search(s) and grants:
                narrowed = True

    for c in CHANNELS:
        if c in no:
            r.channels[c] = "no"
        elif c in ask:
            r.channels[c] = "ask"
        elif c in yes or all_media:
            r.channels[c] = "yes"
        elif yes or narrowed:
            r.channels[c] = "no"  # what a licence doesn't grant stays with the licensor
        else:
            r.channels[c] = "ask"
    if doubt:
        limits.insert(0, doubt)
        r.channels = {c: "no" if v == "no" else "ask" for c, v in r.channels.items()}
    if r.ends:
        r.perpetual = False
    if r.starts and r.ends and r.starts > r.ends:
        r.starts = r.ends = None
        r.evidence.pop("term", None)
    r.territories = [x for x in r.territories if x not in r.excluded]
    r.restrictions = "\n".join(dict.fromkeys(limits))[:4000]
    return r
