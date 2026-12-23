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
    "website": r"web ?sites?|web|home ?pages?|online(?!,? (?:ads?|advert|advertis\w+|video))|property listings?|portals?|blog|landing pages?",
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
_PERPETUAL = re.compile(
    r"(?<!non-)(?<!non )(?<!not )\bperpetual|\bin perpetuity\b|\bno (?:end|expiry) date\b|\bunlimited (?:in )?(?:time|duration|period)\b",
    re.I,
)
_NO = re.compile(
    r"\bnot\b(?! limited| only)|\b(?:can|must|may|shall|will|do|does|is|are)n['’]t\b|\bcannot\b|\bno\b|\bnever\b|\bneither\b|\bnor\b"
    r"|\bexclud\w+|\bexcept\w*|\bprohibit\w*|\bforbid\w*|\bforbidden\b|\bother than\b|\bwithout\b(?! (?:\w+ )?limit)|\brefrain\w*|\bbarred\b|\bbanned\b"
    r"|\breserve[sd]?\b|\bretain\w*|\bremains? (?:with|the property)|\bwithh[eo]ld\w*|\bsave (?:for|that)\b|\bapart from\b|\bunavailable\b"
    r"|\boutside (?:the scope|this)|\bomitted\b|\bceases?\b|\bend(?:s|ed)? immediately",
    re.I,
)
_MAYBE = re.compile(
    r"\bin place of\b|\binstead of\b|\brather than\b|\b(?:further|additional|extra|separate|new|supplementary|another)\w* (?:\w+ )?(?:fees?|payments?|licen[cs]es?|agreements?|permission|terms?|charges?)\b"
    r"|\bfor a further\b|\bmay be (?:added|agreed|negotiated)\b|\bcan be added\b|\b(?:on|upon) (?:request|application|payment)\b|\bsubject to\b"
    r"|\bprior\b|\b(?:with|without|requires?|needs?|obtain\w*|written|after|seek\w*) (?:\w+ ){0,3}(?:consent|approval|permission)\b|\bmust be agreed\b|\bto be agreed\b|\bby (?:agreement|arrangement)\b|\bunless\b|\bprovided that\b"
    r"|\bonly (?:if|after|when|once|with)\b|\binstead of\b|\bin place of\b|\brather than\b|\bnegotia\w+|\bquot(?:e|ed|ation)\b|\boption(?:al|s)?\b|\bask\b|\bpending\b",
    re.I,
)
# A use is granted only by words that grant it, or by a plain list under a heading such as "Permitted use".
_GRANT = re.compile(
    r"\bentitled to (?:use|publish|reproduce)\b|\b(?:may|can) (?:be (?:used|published|reproduced|displayed|shown|printed|posted)|use|publish|reproduce|display|post|print|show)\b"
    r"|\b(?:is|are) (?:hereby )?(?:permitted|allowed|granted|covered|included|cleared|licen[cs]ed)\b|\bpermits?\b|\bgrants?\b|\b(?:give|gives|given)\b.*\bpermission\b"
    r"|\breceives? a\b.*\blicen[cs]e\b|\blicen[cs]e (?:covers|includes)\b|\blicen[cs]ed for\b|\b(?:right|licen[cs]e|permission) to (?:use|publish|reproduce|display)\b"
    r"|\b(?:agree|consent)s? (?:to|that)\b",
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
    r"\b(?:was|were|is|are|has been|have been)(?: hereby)? (?:terminated|void|cancel+ed|revoked|withdrawn|replaced|superseded|amended|varied)\b",
    re.I,
)
# "is not a breach" allows rather than forbids, and "must be removed" is about afterwards. Neither says what may be used.
_NEITHER = re.compile(
    r"\bnot (?:be )?(?:(?:a|an|in|deemed|considered|regarded as) )*(?:breach|infring|violat|prevent|affect)\w*|\b(?:remov\w+ from|take\w* down|deleted from)\b",
    re.I,
)
# Usual phrases that sound like a refusal or a condition and are neither.
_HARMLESS = re.compile(
    r"\b(?:for|during|throughout) the (?:full |whole |entire )?(?:term|duration)(?: of (?:this|the) (?:agreement|licen[cs]e|contract))?\b|"
    r"\bsubject to the (?:terms|conditions|provisions)(?: and conditions)? (?:of|in|set out in) this (?:agreement|licen[cs]e|contract)\b"
    r"|\b(?:without|for no|at no|with no) (?:any )?(?:further|additional|extra) (?:payments?|fees?|charges?|costs?)\b"
    r"|,?\s*\bwithout (?:any )?(?:restrictions?|limitations?|limits?)\b|\bincluding,? (?:but not limited to|without limitation)\b|\bbut not limited to\b"
    r"|,?\s*\bprovided that (?:the )?(?:photographer|licensor|library|artist) is credited\b"
    r"|\b(?:up)?on (?:receipt of )?(?:full )?payment(?: of the (?:agreed )?(?:licen[cs]e )?fee)?(?: in full)?,?(?= the\b)",
    re.I,
)
# A stretch of time attached to a use: that use has its own term.
_SPAN = re.compile(
    r"\b(?i:\d+|one|two|three|four|five|six|nine|ten|twelve|first|last)[- ](?:\w+ )?(?i:days?|weeks?|months?|years?|seasons?)\b"
    r"|\b(?:January|February|March|April|June|July|August|September|October|November|December)\b"
    r"|\b(?:in|until|till|from|since|during|of|by|end|early|mid|late)[ -]May\b|\bMay \d"
)
# Words that a plain grant is made of. Anything beyond them is a condition that people have to see.
_KNOWN = set(
    """a an all also and any anywhere are as entitled be by can channel channels client clients company company's cover covered covers designs display
    displayed following for form forms format formats from full grant granted grants have having hereby illustration image images in included includes
    including is it its licence license licensed licensee licensees licensor may media medium named now known later hereafter invented devised
    developed of on only or organic other own owned page pages paid perpetual permission permitted photo photograph photographs photos picture
    pictures platforms post posts publish published receives reproduce right rights royalty-free such that the their these this to under use used
    uses usage via version web with work works worldwide exclusive non-exclusive nonexclusive above agency brand give gives given i my we our
    allowed allow allows materials material client's licensee's printed regional national online video advertising advertisements adverts ads campaign campaigns out-of-home""".split()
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
    parts = re.split(r"(?<!\b[A-Z]\.)(?<!\bexcl\.)(?<=[.])\s+(?=[A-Za-z\d(\"“])|(?<=;)\s+|\n(?=\d+\.\d)", flat)
    return [" ".join(p.split()) for p in parts if p.strip() and not p.strip().startswith("Signed")]


_BUT = re.compile(
    r"[,(]?\s*\b(?:but not(?! limited)|but excluding|except(?: for)?|excluding|excl\.?|other than|not including|with the (?:exception|exclusion) of|save for"
    r"|apart from|but no|less|minus|bar|barring|but for)(?=\W)",
    re.I,
)


def _parts(body: str) -> list[tuple[str, str]]:
    """(part, whole sentence). "All media except television" grants in its first part and denies in its second."""
    out = []
    for s in sentences(_HARMLESS.sub(" ", body)):
        if m := re.search(
            r",?\s*\bbut (?=(?:it |they |the \w+ )?(?:may|can) (?!not))", s, re.I
        ):  # "may not resell it but may use it on ..."
            out += [(s[: m.start()], s), (s[m.end() :], s)]
            continue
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


def _leftover(s: str) -> str:
    """What a sentence says beyond a plain grant of known uses in known places."""
    text = _FILE.sub(" ", places.strip(_ALL_MEDIA.sub(" ", s)))
    for rx in _CHANNEL.values():
        text = rx.sub(" ", text)
    words = re.findall(r"[^\W_][\w'’,.-]*", _DATE.sub(" ", text))
    return " ".join(
        w for w in words if (x := w.strip(".,'’-").lower().replace("’", "'")) and x not in _KNOWN and not re.fullmatch(r"\d[\d.]?", x)
    )


def _kind(title: str, passages: list[dict]) -> str:
    """A release is the consent of an owner or a person shown, and a yes needs a photographer's licence as well.

    So a document counts as a licence only if its title or opening names one or its licensor.
    """
    opening = f"{title}. " + " ".join(f"{p['heading'] or ''} {p['body']}" for p in passages[:2])[:600]
    if re.search(r"\b(?:release|consent|talent|appearance|model|location)\b(?!.{0,40}\blicen[cs]e agreement)", title, re.I):
        return "release"
    consent = re.search(
        r"\bI,? (?:[\w .,'’-]{0,60} )?(?:am the (?:owner|person|parent)|give|grant|consent|agree|allow|permit|authori[sz]e|hereby)\b"
        r"|\bthe (?:owner|model|talent|artist['’]s estate) (?:permits|allows|grants|consents|agrees)\b",
        opening,
        re.I,
    )
    named = " ".join(p["heading"] or "" for p in passages[:2])
    if re.search(
        r"\b(?:property|model|location|talent|artwork|personal|image) release\b|\b(?:consent|release) form\b|\b(?:model|parental) consent\b",
        named,
        re.I,
    ):
        return "release"
    licence = re.search(
        r"licen[cs]e|licen[cs]or|buyout|usage rights|photograph(?:y|er) agreement|\bthe (?:photographer|library|illustrator|studio)\b",
        opening,
        re.I,
    )
    return "licence" if licence and not consent else "release"


def _month_span(text: str) -> tuple[date, date] | None:
    """ "March 2026 until February 2027" runs from the first day of one month to the last day of the other."""
    m = re.search(rf"\b({_M})\.?\s+(\d{{4}})\s*(?:to|until|till|through|-|–)\s*({_M})\.?\s+(\d{{4}})\b", text, re.I)
    if not m:
        return None
    last = (int(m[4]), _MONTH[m[3].lower()])
    return date(int(m[2]), _MONTH[m[1].lower()], 1), date(*last, calendar.monthrange(*last)[1])


def _pair(s: str) -> bool:
    """Whether the first two dates of a sentence are a start and an end, as in "from A to B" or "starts on A and ends on B"."""
    a, b = list(_DATE.finditer(s))[:2]
    before, between = s[: a.start()], s[a.end() : b.start()]
    joined = re.fullmatch(r"\W*(?:to|until|till|through|up to|and)?\W*(?:and )?(?:the )?\W*", between, re.I) and between.strip()
    ends = re.search(r"\b(?:ends?|ending|expir\w+|runs? until|until|terminates)\b", between, re.I) and len(between.split()) < 9
    return bool((joined or ends) and not re.search(r"\b(?:until|till|ends?|expires?)\b", before, re.I))


def _term(r: Reading, s: str, about: bool) -> bool:
    """Reads a start and an end from one sentence. True if it found something."""
    s = _LATER.sub("", s)  # an option to renew isn't part of the term
    found = dates(s)
    if len(found) >= 2 and not _pair(s):
        return False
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
    where: list[str] = []  # from a clause about the territory
    left_out: list[str] = []
    elsewhere: list[str] = []  # named in passing, used only when there is no such clause
    elsewhere_out: list[str] = []
    aside: dict[str, tuple[dict, str]] = {}
    odd_places: list[str] = []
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
            if about_place:
                clause = " ".join(p["body"].split())  # the whole clause: exceptions often follow
                if not _NEITHER.search(s) and (rest := places.unknown(s.removeprefix("Not included: "))):
                    odd_places.append(rest)
                # "Ireland requires a further licence" leaves Ireland out for now.
                target = left_out if negative or maybe else where
                if not _NEITHER.search(s):
                    target += [x for x in found if x not in target]
                    if found:
                        keep("excluded" if target is left_out else "territories", p, clause)
            elif found and not re.search(
                r"\b(?:registered|based|incorporated|established|located|resident|address|law|courts?)\b", s, re.I
            ):
                if negative or maybe:
                    elsewhere_out += [x for x in found if x not in elsewhere_out and x != "Worldwide"]
                    aside.setdefault("excluded", (p, whole))
                elif _GRANT.search(s) or (grants and "Worldwide" in found):
                    elsewhere += [x for x in found if x not in elsewhere]
                    aside.setdefault("territories", (p, whole))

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
                rest = _leftover(s)
                if _SPAN.search(s) or dates(s):
                    ask |= set(CHANNELS) if broad else named  # "television until June": this use has its own term
                    limits.append(whole)
                    for c in named:
                        keep(f"channel:{c}", p, whole)
                elif (_GRANT.search(s) and not re.search(r"\bif\b|\bwhen\b|\bonce\b", s, re.I)) or (grants and not rest):
                    if rest:
                        limits.append(whole)  # "for non-commercial purposes", "up to 5,000 copies"
                    if broad and rest:
                        ask |= set(CHANNELS) - named
                    all_media |= broad and not rest
                    yes |= named
                    narrowed |= bool(_ONLY.search(s))
                    keep("channels", p, whole)
                    for c in named:
                        keep(f"channel:{c}", p, whole)
                else:
                    # Mentioned, but not in words that grant it: "Rates for television are in Schedule B".
                    (ask if grants else seen).update(CHANNELS if broad else named)
                    if grants:
                        limits.append(whole)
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
    if where or left_out or odd_places:
        r.territories, r.excluded = where, left_out
    else:
        r.territories, r.excluded = elsewhere, elsewhere_out
        for name, (p, quote) in aside.items():
            keep(name, p, quote)
    if odd_places:
        limits.insert(0, f"The territory has words that weren't understood, so it has to be set by hand: {'; '.join(odd_places)}.")
        r.territories, r.excluded = [], []
    r.territories = [x for x in r.territories if x not in r.excluded]
    if any(
        re.search(r"\bwhichever\b|\bas long as\b|\bterminat\w+|\bannual\b", p["body"], re.I)
        for p in passages
        if re.search(r"term|duration|period", p["heading"] or "", re.I)
    ):
        limits.append("The term has a condition. Read the term clause.")
    r.restrictions = "\n".join(dict.fromkeys(limits))[:4000]
    return r
