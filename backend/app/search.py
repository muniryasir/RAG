"""Finding things: by meaning and by keyword at once, merged, then re-ranked. Photos are also found by content."""

import math
import re
from dataclasses import dataclass, field
from uuid import UUID

from . import models
from .access import visible
from .auth import User

POOL = 40  # candidates from each search
RERANK = 24  # candidates the re-ranker reads
RRF_K = 60
RELEVANT = 0.05  # re-ranker score (0 to 1) from which a passage counts as relevant
SIMILAR = 0.64  # or this closeness in meaning: the re-ranker misses some short and loosely worded questions
SUPPORTING = 0.005  # once one passage passes, others above this come along: a clause often lacks the asked words
LOOKS_LIKE = 0.245  # CLIP similarity below which a photo doesn't show what was asked


@dataclass
class Filters:
    client_id: UUID | None = None
    project_id: UUID | None = None
    kind: str | None = None
    asset_ids: list[UUID] | None = None  # only these files. An empty list finds nothing.

    def sql(self) -> tuple[str, dict]:
        parts, p = [], {}
        for col in ("client_id", "project_id", "kind"):
            if (v := getattr(self, col)) is not None:
                parts.append(f" AND a.{col} = %(f_{col})s")
                p[f"f_{col}"] = v
        if self.asset_ids is not None:
            parts.append(" AND a.id = ANY(%(f_assets)s)")
            p["f_assets"] = self.asset_ids
        return "".join(parts), p


@dataclass
class Hit:
    chunk_id: int
    asset_id: UUID
    title: str
    kind: str
    client: str
    source: str
    page: int | None
    heading: str | None
    body: str
    at_seconds: float | None = None
    meaning_rank: int | None = None
    keyword_rank: int | None = None
    similarity: float | None = None
    fused: float = 0.0
    score: float = 0.0

    @property
    def relevant(self) -> bool:
        return self.score >= RELEVANT or (self.similarity or 0) >= SIMILAR


@dataclass
class Found:
    hits: list[Hit] = field(default_factory=list)  # best first, re-ranked
    images: list[tuple[UUID, float]] = field(default_factory=list)  # (asset, similarity), best first


_COLS = "ch.id AS chunk_id, a.id AS asset_id, a.title, a.kind, cl.name AS client, ch.source, ch.page, ch.heading, ch.body, ch.at_seconds"
_FROM = "FROM chunks ch JOIN assets a ON a.id = ch.asset_id JOIN clients cl ON cl.id = a.client_id"


def find(c, user: User, query: str, filters: Filters | None = None) -> Found:
    see, params = visible(user)
    more, extra = (filters or Filters()).sql()
    where = f"{see}{more}"
    params |= extra | {"q": query, "v": models.embed_query(query), "n": POOL}

    meaning = c.execute(
        f"SELECT {_COLS}, 1 - (ch.embedding <=> %(v)s) AS similarity {_FROM} WHERE {where}"
        f" ORDER BY ch.embedding <=> %(v)s, ch.id LIMIT %(n)s",
        params,
    ).fetchall()
    # Any of the words may match. The ranking and the re-ranker decide how much that is worth.
    keyword = c.execute(
        f"WITH q AS (SELECT replace(plainto_tsquery('english', %(q)s)::text, '&', '|')::tsquery AS t)"
        f" SELECT {_COLS} {_FROM}, q WHERE ch.tsv @@ q.t AND {where}"
        f" ORDER BY ts_rank_cd(ch.tsv, q.t, 1) DESC, ch.id LIMIT %(n)s",
        params,
    ).fetchall()
    merged: dict[int, Hit] = {}
    for rows, attr in ((meaning, "meaning_rank"), (keyword, "keyword_rank")):
        for rank, row in enumerate(rows, 1):
            h = merged.setdefault(row["chunk_id"], Hit(**row))
            setattr(h, attr, rank)
            h.fused += 1 / (RRF_K + rank)
    hits = sorted(merged.values(), key=lambda h: -h.fused)[:RERANK]
    scores = models.rerank(query, [f"{h.title}. {h.heading or ''}\n{h.body}" for h in hits])
    for h, s in zip(hits, scores, strict=True):
        h.score = 1 / (1 + math.exp(-s))
    hits.sort(key=lambda h: -h.score)

    if _CODE.search(query):  # "LT-207" describes no picture, but the model would still match one
        return Found(hits)
    params["v"] = models.embed_for_images([f"a photo of {_picture(query)}"])[0]
    images = c.execute(
        f"SELECT a.id, max(1 - (iv.embedding <=> %(v)s)) AS s FROM image_vectors iv JOIN assets a ON a.id = iv.asset_id"
        f" WHERE {where} GROUP BY a.id ORDER BY s DESC, a.id LIMIT 24",  # a video counts as its best frame
        params,
    ).fetchall()
    return Found(hits, [(r["id"], r["s"]) for r in images if r["s"] >= LOOKS_LIKE])


_CODE = re.compile(r"\b[A-Za-z]{1,5}-?\d{2,}\b")
_WRAPPING = re.compile(
    r"^(?:please\s+)?(?:(?:can|could) (?:you|i|we)\s+)?(?:show|find|give|get|see|list|do (?:you|we) have|have (?:you|we) got"
    r"|are there|is there)"
    r"\s+(?:me\s+|us\s+)?|\b(?:any|some|all|the)?\s*\b(?:photo(?:graph)?s?|pictures?|images?|shots?)\s+(?:of|with|showing|that show)\b"
    r"|\b(?:in (?:them|it)|please)\b|\?",
    re.I,
)


def _picture(query: str) -> str:
    """ "Show me photos with water in them" becomes "water": the image model matches descriptions, not requests."""
    return " ".join(_WRAPPING.sub(" ", query).split()) or query


def with_every_word(c, user: User, query: str, filters: Filters | None = None) -> list[dict]:
    """Files with a passage that contains all the words. A search box must never miss these, however they score."""
    see, params = visible(user)
    more, extra = (filters or Filters()).sql()
    return c.execute(
        f"WITH q AS (SELECT plainto_tsquery('english', %(q)s) AS t)"
        f" SELECT * FROM (SELECT DISTINCT ON (a.id) a.id AS asset_id, ch.source, ch.page, ch.heading, ch.body, ch.at_seconds,"
        f" ts_rank_cd(ch.tsv, q.t, 1) AS rank, lower(a.title) = lower(%(q)s) AS named {_FROM}, q WHERE ch.tsv @@ q.t AND {see}{more}"
        f" ORDER BY a.id, (ch.source = 'document') DESC, rank DESC) x ORDER BY rank DESC, asset_id LIMIT 200",
        params | extra | {"q": query},
    ).fetchall()


def library(c, user: User, query: str, filters: Filters | None = None) -> list[dict]:
    """One row per file for the search box, joining relevant passages, exact words and look-alike photos."""
    found = find(c, user, query, filters)
    out: dict[UUID, dict] = {}

    def add(asset_id: UUID, rank: int, weight: float = 1.0) -> dict:
        o = out.setdefault(asset_id, {"id": asset_id, "score": 0.0, "match": None, "looks_like": False})
        o["score"] += weight / (RRF_K + rank)
        return o

    seen: list[UUID] = []
    for h in found.hits:
        if h.score >= RELEVANT and h.asset_id not in seen:
            seen.append(h.asset_id)
            add(h.asset_id, len(seen))["match"] = {
                "page": h.page,
                "heading": h.heading,
                "body": h.body[:280],
                "source": h.source,
                "at": h.at_seconds,
            }
    for rank, r in enumerate(with_every_word(c, user, query, filters), 1):
        o = add(r["asset_id"], rank, 0.9)
        o["score"] += r["named"]  # someone who types a file's exact title wants that file first
        o["match"] = o["match"] or {k: r[k] for k in ("page", "heading", "source")} | {"body": r["body"][:280], "at": r["at_seconds"]}
    for rank, (asset_id, _) in enumerate(found.images, 1):
        add(asset_id, rank)["looks_like"] = True
    return sorted(out.values(), key=lambda o: -o["score"])
