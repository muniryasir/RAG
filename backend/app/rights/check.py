"""Decides whether a planned use fits the contracts. Plain rules, with a clause behind every reason.

A language model never makes this decision. It can help to read a contract, but a person confirms that reading,
and from there the answer to "may we?" is the same every time.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

from .places import covers
from .reading import CHANNELS, channels_in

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


def _one(lic: dict, channel: str | None, territories: list[str], start: date, end: date) -> list[Reason]:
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
    for territory in territories:
        if not lic["territories"]:
            if lic["kind"] == "licence" or lic["excluded"]:
                add("ask", f"No territory is recorded for the {lic['kind']}.", "territories")
            continue
        covered = covers(lic["territories"], lic["excluded"], territory)
        where = f"The territory is {', '.join(lic['territories'])}" + (f" without {', '.join(lic['excluded'])}" if lic["excluded"] else "")
        clause = (ev.get("territories") or {}).get("quote", "")
        proof = "excluded" if ev.get("excluded") and covered != "yes" else "territories"
        if covered == "yes":
            add("yes", f"The territory covers {territory}." if territory != "Worldwide" else "The licence is worldwide.", proof)
        elif covered == "ask":
            add("ask", f"{where}, which covers only part of {territory}.", proof)
        elif channel and channel in channels_in(clause):
            add("ask", f"{where}, but the clause says more about this kind of use.", proof)
        else:
            add("no", f"{where}. It doesn't include {territory}.", proof)
    if not lic["confirmed_at"]:
        out.append(Reason("ask", f"Nobody has confirmed the reading of this {lic['kind']} yet.", str(lic["document_id"]), lic["title"]))
    if not lic["approved"]:
        text = f"Nobody has confirmed yet that this {lic['kind']} is about this image."
        out.append(Reason("ask", text, str(lic["document_id"]), lic["title"]))
    return out


def _worst(reasons: list[Reason]) -> str:
    return max((r.verdict for r in reasons), key=_ORDER.__getitem__, default="yes")


def check(
    licences: list[dict], hidden: int, channel: str | None, territories: list[str], start: date, end: date | None = None, unclear: str = ""
) -> Result:
    """`licences` are the records this person may read, `hidden` counts linked contracts they may not.

    `unclear` holds the words of the plan that weren't understood. They can only make the answer more careful.
    """
    end = end or start
    grants = [_one(lic, channel, territories, start, end) for lic in licences if lic["kind"] == "licence"]
    consents = [_one(lic, channel, territories, start, end) for lic in licences if lic["kind"] == "release"]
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
    if unclear:
        reasons.append(Reason("ask", f"This part of the plan wasn't understood, so it wasn't checked: {unclear}."))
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
    """The mark on a photo and the date that matters. It never looks better than the check would answer today.

    none, hidden, draft (not confirmed), unclear, upcoming, expired, soon (ends within 60 days) or active.
    """
    today = today or date.today()
    grants = [lic for lic in licences if lic["kind"] == "licence"]
    consents = [lic for lic in licences if lic["kind"] == "release"]
    if not grants:
        return {"state": "hidden" if hidden else "none", "until": None}

    def last(lic):
        return lic["ends"] or date.max

    def settled(lic):
        return bool(lic["confirmed_at"] and lic["approved"])

    running = [g for g in grants if (not g["starts"] or g["starts"] <= today) and last(g) >= today]
    if not running:
        ahead = [g["starts"] for g in grants if last(g) >= today]
        return {"state": "upcoming", "until": min(ahead)} if ahead else {"state": "expired", "until": max(map(last, grants))}
    known = [g for g in running if g["ends"] or g["perpetual"]]
    best = max(known or running, key=lambda g: (settled(g), last(g)))
    needed = [best, *consents]  # a photo is only usable while every release runs too
    until = min(map(last, needed))
    if until < today:
        return {"state": "expired", "until": until}
    if ahead := [x["starts"] for x in consents if x["starts"] and x["starts"] > today]:
        return {"state": "upcoming", "until": max(ahead)}
    until = None if until == date.max else until
    if not all(map(settled, needed)):
        return {"state": "draft", "until": until}
    if hidden or any(not x["ends"] and not x["perpetual"] for x in needed):
        return {"state": "unclear", "until": until}
    return {"state": "soon" if until and until - today <= SOON else "active", "until": until}
