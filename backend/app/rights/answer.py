"""Answers "may we use this?" in chat. The verdict comes from the check, never from a language model."""

from uuid import UUID

from ..auth import User
from ..search import Filters
from . import check, question, store
from .reading import CHANNELS

HEAD = {
    "yes": "**Yes, under the contracts on file.**",
    "ask": "**Check first.** The contracts on file don't settle it.",
    "no": "**No, not under the contracts on file.**",
}


class _Sources:
    """Numbers the clauses as they are used."""

    def __init__(self, c):
        self.c, self.client, self.items, self.index = c, "", [], {}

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

    def record(self, licences: list[dict]) -> None:
        """Every contract that shaped the answer is a source, cited or not. If one is later closed to this person, the
        answer is hidden with it."""
        have = {s["asset_id"] for s in self.items}
        for x in licences:
            if str(x["document_id"]) not in have:
                self.add(x["document_id"], x["title"], "document", None, "")


def _span(u: question.Use) -> str:
    if not u.dated:
        return f"today, {check.day(u.start)}"
    return check.day(u.start) if u.start == u.end else f"{check.day(u.start)} to {check.day(u.end)}"


def _escape(t: str) -> str:
    return t.replace("[", "\\[")


def answer(c, user: User, q: str, filters: Filters, files: list[UUID] | None = None) -> tuple[str, list[dict]] | None:
    """(text, sources), or None when the question isn't about using an image we can name."""
    if not question.about_rights(q):
        return None
    named = question.images_named(c, user, q, filters)
    if files and not named.images:
        # "Can we use this on TV?" Words that aren't understood, such as another file's name, still lead to "check first".
        named = question.Named(question.images(c, user, Filters(asset_ids=files)))
    if not named.images:
        return None
    use = question.use(q)
    clients = {w for i in named.images for w in question._words(i["client"]) | set(i["client"].lower().split())}
    unclear = question.unclear(use, named.words | clients)
    known = store.for_images(c, user, [i["id"] for i in named.images])
    src = _Sources(c)
    parts = []
    for im in named.images:
        src.client = im["client"]
        photo = src.add(im["id"], im["title"], "image", None, im["title"])
        name = f"{_escape(im['title'])} [{photo}]"
        licences, hidden = known[im["id"]]
        alone = len(named.images) == 1
        lines = [] if alone else [f"## {name}"]
        results = [(ch, check.check(licences, hidden, ch, use.territories, use.start, use.end, unclear)) for ch in use.channels or [None]]
        lines += _write(results, licences, name if alone else "", src)
        parts.append("\n".join(lines))
        src.record(licences)
    asked = [*(CHANNELS[ch] for ch in use.channels), *use.territories, _span(use)]
    parts.append(f"Checked for: {'; '.join(asked)}. Ask the person who handles rights before you publish.")
    return "\n\n".join(parts), src.items


def _write(results, licences, name, src) -> list[str]:
    about = f" This is about {name}." if name else ""
    channel, r = results[0]
    if r.verdict == "none":
        return [f"**No licence is on file{f' for {name}' if name else ''}.** Don't use it until you have one."]
    if len(results) > 1:
        out = [about.strip()] if about else []
        for ch, x in results:
            out += ["", f"**{CHANNELS[ch]}: { {'yes': 'yes', 'no': 'no', 'ask': 'check first'}[x.verdict] }**", *_reasons(x, src)]
        return out + _notes(next((x for _, x in results if x.verdict != "no"), r), src)
    if channel:
        return [HEAD[r.verdict] + about, "", *_reasons(r, src), *_notes(r, src)]
    # No kind of use was named, so there is nothing to say yes to. Say how things stand and what is covered.
    head = {"yes": "**The licence is running.**", "ask": HEAD["ask"], "no": HEAD["no"]}[r.verdict]
    out = [head + about, "", *_reasons(r, src)]
    if r.verdict != "no":
        grants = [x for x in licences if x["kind"] == "licence"]
        consents = [x for x in licences if x["kind"] == "release"]
        ok = [
            title
            for k, title in CHANNELS.items()
            if any(g["channels"].get(k) == "yes" for g in grants) and all(x["channels"].get(k) == "yes" for x in consents)
        ]
        where = sorted({t for g in grants for t in g["territories"]})
        less = sorted({t for g in grants for t in g["excluded"]})
        if ok:
            place = f" Territory: {', '.join(where) or 'not recorded'}{f', without {", ".join(less)}' if less else ''}."
            out += ["", f"Covered uses: {', '.join(ok)}.{place} Name the use and the country to check it."]
    return out + _notes(r, src)


def _reasons(result: check.Result, src: _Sources) -> list[str]:
    """What decides it: for a no or a check, only the points against."""
    shown = result.reasons if result.verdict == "yes" else [r for r in result.reasons if r.verdict != "yes"]
    lines = []
    for r in shown:
        quote = f" “{_escape(r.clause['quote'])}”" if r.clause and r.verdict != "yes" else ""
        lines.append(f"- {_escape(r.text)}{quote}{src.cite(r)}")
    return lines


def _notes(result: check.Result, src: _Sources) -> list[str]:
    if result.verdict == "no" or not result.notes:
        return []
    return ["", "These conditions apply too:", *(f"- {_escape(n.text)}{src.cite(n)}" for n in result.notes[:6])]
