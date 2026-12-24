"""Measures the search on questions with known answers, so a change can be judged by numbers and not by one good example.

It compares each step: keywords alone, meaning alone, the two merged, and merged with re-ranking.
"""

from collections.abc import Callable
from pathlib import Path

import yaml

from . import chat, db, search
from .auth import User

METHODS: dict[str, Callable[[search.Hit], float | None]] = {
    "Keywords only": lambda h: h.keyword_rank and -h.keyword_rank,
    "Meaning only": lambda h: h.meaning_rank and -h.meaning_rank,
    "Both, merged": lambda h: h.fused,
    "Both, merged and re-ranked": lambda h: h.score,
}


def _right(h: search.Hit, q: dict) -> bool:
    return h.source == "document" and h.title == q["file"] and (not q.get("part") or h.heading == q["part"])


def run(questions: list[dict]) -> dict:
    with db.conn() as c:
        row = c.execute("SELECT id, email, name, is_admin FROM users WHERE is_admin ORDER BY created_at LIMIT 1").fetchone()
        titles = {r["id"]: r["title"] for r in c.execute("SELECT id, title FROM assets")}
        user, found = User(**row), {}
        for q in questions:
            found[q["ask"]] = search.find(c, user, q["ask"])
        # The same rule as in the app: without any source, the answer is "I couldn't find this".
        stopped = {q["ask"] for q in questions if not chat.evidence(c, user, found[q["ask"]])}

    text = [q for q in questions if q.get("file")]
    pictures = [q for q in questions if q.get("image")]
    nothing = [q for q in questions if not q.get("file") and not q.get("image")]
    ranks: dict[str, list[int | None]] = {}
    for name, key in METHODS.items():
        ranks[name] = []
        for q in text:
            hits = sorted((h for h in found[q["ask"]].hits if key(h) is not None and h.source == "document"), key=lambda h: -key(h))
            ranks[name].append(next((i for i, h in enumerate(hits, 1) if _right(h, q)), None))
    images = [next((i for i, (a, _) in enumerate(found[q["ask"]].images, 1) if titles[a] == q["image"]), None) for q in pictures]

    def answers(q):
        return q["ask"] not in stopped

    return {
        "ranks": ranks,
        "images": images,
        "answered": [q["ask"] for q in text if answers(q)],
        "refused": [q["ask"] for q in nothing if not answers(q)],
        "missed": [q["ask"] for q, r in zip(text, ranks["Both, merged and re-ranked"], strict=True) if not r or r > 3],
        "silent": [q["ask"] for q in text if not answers(q)],
        "fooled": [q["ask"] for q in nothing if answers(q)],
        "counts": (len(text), len(pictures), len(nothing)),
    }


def report(r: dict) -> str:
    text, pictures, nothing = r["counts"]

    def share(ranks, top):
        n = sum(1 for x in ranks if x and x <= top)
        return f"{n / len(ranks):.0%} ({n})"

    lines = [
        "# How well the search works",
        "",
        f"Measured on {text + pictures + nothing} questions about the demo files, with known results: {text} are answered by one"
        f" passage, {pictures} by a picture, and {nothing} by nothing in the files. The demo library is small and the questions were"
        " written by the same people as the search, so read this as a check for changes, not as a promise for other libraries.",
        "",
        "## Finding the right passage",
        "",
        "| Method | In first place | In the first 3 | In the first 8 |",
        "|---|---|---|---|",
        *(f"| {name} | {share(x, 1)} | {share(x, 3)} | {share(x, 8)} |" for name, x in r["ranks"].items()),
        "",
        "The answers are written from the first 8 passages.",
        "",
        "## Finding the right picture by describing it",
        "",
        f"First place: {share(r['images'], 1)}. In the first 3: {share(r['images'], 3)}.",
        "",
        "## Knowing when to answer",
        "",
        f"- Of {text} questions with an answer, {len(r['answered'])} were let through to the answer step.",
        f'- Of {nothing} questions without one, {len(r["refused"])} were stopped with "I couldn\'t find this" before any language model'
        " was asked. The others reach the answer step, where a language model can still say that the sources don't answer them.",
        "",
        "## Where it still fails",
        "",
        *(f"- Right passage not in the first 3: {q}" for q in r["missed"]),
        *(f"- Stopped although the files have the answer: {q}" for q in r["silent"]),
        *(f"- Let through although the files have no answer: {q}" for q in r["fooled"]),
        "",
        "Run it again with `python -m app.cli evaluate` after loading the demo.",
        "",
    ]
    return "\n".join(lines)


def load(path: Path) -> list[dict]:
    return yaml.safe_load(path.read_text("utf-8"))
