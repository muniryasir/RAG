"""Answers "may we use this?" in chat. The verdict comes from the check, never from a language model."""

from uuid import UUID

from ..auth import User
from . import check, question, store
from .reading import CHANNELS

HEAD = {
    "yes": "**Yes, under the contracts on file.**",
    "ask": "**Check first.** The contracts on file don't settle it.",
    "no": "**No, not under the contracts on file.**",
}


class _Sources:
    """Numbers the clauses as they are used."""

    def __init__(self, c, client: str):
        self.c, self.client, self.items, self.index = c, client, [], {}

    def cite(self, r: check.Reason) -> str:
        if not r.document_id or not r.clause:
            return ""
        key = (r.document_id, r.clause["heading"], r.clause["page"])
        if key not in self.index:
            row = self.c.execute(
                "SELECT body FROM chunks WHERE asset_id = %s AND source = 'document' AND heading IS NOT DISTINCT FROM %s"
                " AND page IS NOT DISTINCT FROM %s ORDER BY ord LIMIT 1",
                key,
            ).fetchone()
            self.index[key] = self.add(r.document_id, r.title, "document", r.clause, row["body"] if row else r.clause["quote"])
        return f" [{self.index[key]}]"

    def add(self, asset_id, title, kind, clause, body) -> int:
        n = len(self.items) + 1
        place = {"page": clause and clause["page"], "heading": clause and clause["heading"], "source": "document" if clause else "card"}
        about = {"asset_id": str(asset_id), "title": title, "kind": kind, "client": self.client, "body": body}
        self.items.append({"n": n, **about, **place, "why": "rights", "sure": True})
        return n


def _span(u: question.Use) -> str:
    if not u.dated:
        return f"today, {check.day(u.start)}"
    return check.day(u.start) if u.start == u.end else f"{check.day(u.start)} to {check.day(u.end)}"


def _escape(t: str) -> str:
    return t.replace("[", "\\[")


def answer(c, user: User, q: str, client_id: UUID | None) -> tuple[str, list[dict]] | None:
    """(text, sources), or None when the question isn't about using an image we can name."""
    if not question.about_rights(q):
        return None
    images = question.images_named(c, user, q, client_id)
    if not images:
        return None
    use = question.use(q)
    known = store.for_images(c, user, [i["id"] for i in images])
    src = _Sources(c, images[0]["client"])
    parts = []
    for im in images:
        src.client = im["client"]
        photo = src.add(im["id"], im["title"], "image", None, im["title"])
        name = f"{_escape(im['title'])} [{photo}]"
        licences, hidden = known[im["id"]]
        lines = [f"## {name}"] if len(images) > 1 else []
        if len(use.channels) > 1:
            lines += _several(licences, hidden, use, src, name, len(images) == 1)
        else:
            lines += _one(licences, hidden, use, src, name, len(images) == 1)
        parts.append("\n".join(lines))
    asked = [*(CHANNELS[ch] for ch in use.channels), *([use.territory] if use.territory else []), _span(use)]
    parts.append(f"Checked for: {'; '.join(asked)}. Ask the person who handles rights before you publish.")
    return "\n\n".join(parts), src.items


def _reasons(result: check.Result, src: _Sources) -> list[str]:
    """What decides it: for a no or a check, only the points against."""
    shown = result.reasons if result.verdict == "yes" else [r for r in result.reasons if r.verdict != "yes"]
    lines = []
    for r in shown:
        quote = f" “{_escape(r.clause['quote'])}”" if r.clause and r.verdict != "yes" else ""
        lines.append(f"- {r.text}{quote}{src.cite(r)}")
    return lines


def _notes(result: check.Result, src: _Sources) -> list[str]:
    if result.verdict == "no" or not result.notes:
        return []
    return ["", "These conditions apply too:", *(f"- {_escape(n.text)}{src.cite(n)}" for n in result.notes[:4])]


def _one(licences, hidden, use, src, name, alone) -> list[str]:
    channel = use.channels[0] if use.channels else None
    r = check.check(licences, hidden, channel, use.territory, use.start, use.end)
    if r.verdict == "none":
        return [f"**No licence is on file{f' for {name}' if alone else ''}.** Don't use it until you have one."]
    head = HEAD[r.verdict]
    if alone:
        head += f" This is about {name}."
    out = [head, "", *_reasons(r, src)]
    if not channel and r.verdict != "no":
        grants = [lic for lic in licences if lic["kind"] == "licence"]
        ok = [n for k, n in CHANNELS.items() if any(g["channels"].get(k) == "yes" for g in grants)
              and all(x["channels"].get(k) != "no" for x in licences if x["kind"] == "release")]  # fmt: skip
        if ok:
            out += ["", f"Covered: {', '.join(ok)}."]
    return out + _notes(r, src)


def _several(licences, hidden, use, src, name, alone) -> list[str]:
    results = [(ch, check.check(licences, hidden, ch, use.territory, use.start, use.end)) for ch in use.channels]
    if results[0][1].verdict == "none":
        return [f"**No licence is on file{f' for {name}' if alone else ''}.** Don't use it until you have one."]
    out = [f"This is about {name}."] if alone else []
    for ch, r in results:
        out += ["", f"**{CHANNELS[ch]}: {({'yes': 'yes', 'no': 'no', 'ask': 'check first'})[r.verdict]}**", *_reasons(r, src)]
    return out + _notes(max((r for _, r in results), key=lambda r: r.verdict == "yes"), src)
