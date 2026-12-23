"""Decides whether a planned use fits the contracts. Plain rules, with a clause behind every reason.

A language model never makes this decision. It can help to read a contract, but a person confirms that reading,
and from there the answer to "may we?" is the same every time.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

from .reading import CHANNELS, channels_in, covers

SOON = timedelta(days=60)
_ORDER = {"yes": 0, "ask": 1, "no": 2}


@dataclass
class Reason:
    verdict: str  # yes, ask or no
    text: str
    document_id: str | None = None
    title: str | None = None
    clause: dict | None = None  # {"page", "heading", "quote"}


@dataclass
class Result:
    verdict: str  # yes, ask, no, or none (nothing on file)
    reasons: list[Reason] = field(default_factory=list)
    notes: list[Reason] = field(default_factory=list)  # restrictions and credits that apply to any use


def day(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


def _one(lic: dict, channel: str | None, territory: str | None, start: date, end: date) -> list[Reason]:
    ev = lic["evidence"]
    out: list[Reason] = []

    def add(verdict: str, text: str, clause: str) -> None:
        out.append(Reason(verdict, text, str(lic["document_id"]), lic["title"], ev.get(clause) or None))

    if lic["ends"] and end > lic["ends"]:
        when = "ended" if lic["ends"] < date.today() else "ends"
        add("no", f"The {lic['kind']} {when} on {day(lic['ends'])}.", "term")
    elif lic["starts"] and start < lic["starts"]:
        add("no", f"The {lic['kind']} starts on {day(lic['starts'])}.", "term")
    elif lic["perpetual"] and not lic["ends"]:
        add("yes", f"The {lic['kind']} has no end date.", "term")
    elif lic["ends"]:
        add("yes", f"The {lic['kind']} runs until {day(lic['ends'])}.", "term")
    else:
        add("ask", f"No end date is recorded for the {lic['kind']}.", "term")
    if channel:
        name, state = CHANNELS[channel], lic["channels"].get(channel, "ask")
        proof = f"channel:{channel}" if ev.get(f"channel:{channel}") else "channels"
        if state == "yes":
            add("yes", f"{name} is covered.", proof)
        elif state == "ask":
            add("ask", f"{name}: this needs further permission, or the contract isn't clear about it.", proof)
        elif ev.get(f"channel:{channel}"):
            add("no", f"{name} is not covered.", proof)
        else:
            add("no", f"{name} is not among the permitted uses.", proof)
    if territory:
        if not lic["territories"]:
            if lic["kind"] == "licence":
                add("ask", "No territory is recorded for the licence.", "territories")
        elif covers(lic["territories"], territory):
            add("yes", f"The territory covers {territory}." if territory != "Worldwide" else "The licence is worldwide.", "territories")
        else:
            where = f"The territory is {', '.join(lic['territories'])}"
            clause = (ev.get("territories") or {}).get("quote", "")
            if channel and channel in channels_in(clause):
                add("ask", f"{where}, but the clause says more about this kind of use.", "territories")
            else:
                add("no", f"{where}.", "territories")
    if not lic["confirmed_at"]:
        out.append(Reason("ask", f"Nobody has confirmed the reading of this {lic['kind']} yet.", str(lic["document_id"]), lic["title"]))
    return out


def _worst(reasons: list[Reason]) -> str:
    return max((r.verdict for r in reasons), key=_ORDER.__getitem__, default="yes")


def check(licences: list[dict], hidden: int, channel: str | None, territory: str | None, start: date, end: date | None = None) -> Result:
    """`licences` are the records this person may read. `hidden` counts linked contracts they may not."""
    end = end or start
    grants = [_one(lic, channel, territory, start, end) for lic in licences if lic["kind"] == "licence"]
    consents = [_one(lic, channel, territory, start, end) for lic in licences if lic["kind"] == "release"]
    reasons: list[Reason] = []
    if grants:
        reasons += min(grants, key=lambda g: _ORDER[_worst(g)])  # one licence that allows the use is enough
    elif hidden:
        reasons.append(Reason("ask", "Its rights are in a contract you can't open. Ask an editor of this client."))
    elif consents:
        reasons.append(Reason("ask", "There is a release from the owner, but no licence from the photographer."))
    else:
        return Result("none", [Reason("no", "No licence is on file.")])
    if grants and hidden:
        reasons.append(Reason("ask", "Another contract for this image is in a place you can't open."))
    for c in consents:
        reasons += c  # every release has to allow it
    verdict = _worst(reasons)
    reasons.sort(key=lambda r: -_ORDER[r.verdict])
    notes = []
    for lic in licences:
        who = (str(lic["document_id"]), lic["title"])
        notes += [Reason("ask", line, *who) for line in lic["restrictions"].split("\n") if line.strip()]
        if lic["credit"]:
            notes.append(Reason("ask", f"Credit: {lic['credit']}", *who, lic["evidence"].get("credit")))
    return Result(verdict, reasons, notes)


def status(licences: list[dict], hidden: int, today: date | None = None) -> dict:
    """The mark on a photo: none, hidden, draft, upcoming, expired, soon or active, and the date that matters."""
    today = today or date.today()
    grants = [lic for lic in licences if lic["kind"] == "licence"]
    if not grants:
        return {"state": "hidden" if hidden else "none", "until": None}

    def last(lic):
        return lic["ends"] or date.max

    running = [g for g in grants if (not g["starts"] or g["starts"] <= today) and last(g) >= today]
    if running:
        best = max(running, key=lambda g: (g["confirmed_at"] is not None, last(g)))
    else:
        ahead = [g for g in grants if last(g) >= today]
        if ahead:
            return {"state": "upcoming", "until": min(g["starts"] for g in ahead)}
        return {"state": "expired", "until": max(map(last, grants))}
    # The photo is only usable while every release runs too.
    until = min([last(best), *(last(r) for r in licences if r["kind"] == "release")])
    if until < today:
        return {"state": "expired", "until": until}
    until_or_none = None if until == date.max else until
    if any(not lic["confirmed_at"] for lic in [best, *(r for r in licences if r["kind"] == "release")]):
        return {"state": "draft", "until": until_or_none}
    return {"state": "soon" if until - today <= SOON else "active", "until": until_or_none}
