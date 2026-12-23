"""Finding things: by meaning and by keyword at once, merged, then re-ranked. Photos are also found by content."""

import math
from dataclasses import dataclass, field
from uuid import UUID

from . import models
from .access import visible
from .auth import User

POOL = 40  # candidates from each search
RERANK = 24  # candidates the re-ranker reads
RRF_K = 60
RELEVANT = 0.05  # re-ranker score (0 to 1) the best passage needs before a question counts as answerable
SUPPORTING = 0.005  # once one passage passes, others above this come along: a clause often lacks the asked words
LOOKS_LIKE = 0.255  # CLIP similarity below which a photo doesn't show what was asked


@dataclass
class Filters:
    client_id: UUID | None = None
    project_id: UUID | None = None
    kind: str | None = None

    def sql(self) -> tuple[str, dict]:
        parts, p = [], {}
        for col in ("client_id", "project_id", "kind"):
            if (v := getattr(self, col)) is not None:
                parts.append(f" AND a.{col} = %(f_{col})s")
                p[f"f_{col}"] = v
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
    meaning_rank: int | None = None
    keyword_rank: int | None = None
    fused: float = 0.0
    score: float = 0.0


@dataclass
class Found:
    hits: list[Hit] = field(default_factory=list)  # best first, re-ranked
    images: list[tuple[UUID, float]] = field(default_factory=list)  # (asset, similarity), best first


_COLS = "ch.id AS chunk_id, a.id AS asset_id, a.title, a.kind, cl.name AS client, ch.source, ch.page, ch.heading, ch.body"
_FROM = "FROM chunks ch JOIN assets a ON a.id = ch.asset_id JOIN clients cl ON cl.id = a.client_id"


def find(c, user: User, query: str, filters: Filters | None = None) -> Found:
    see, params = visible(user)
    more, extra = (filters or Filters()).sql()
    where = f"{see}{more}"
    params |= extra | {"q": query, "v": models.embed_query(query), "n": POOL}

    meaning = c.execute(f"SELECT {_COLS} {_FROM} WHERE {where} ORDER BY ch.embedding <=> %(v)s, ch.id LIMIT %(n)s", params).fetchall()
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

    params["v"] = models.embed_for_images([query])[0]
    images = c.execute(
        f"SELECT a.id, 1 - (iv.embedding <=> %(v)s) AS s FROM image_vectors iv JOIN assets a ON a.id = iv.asset_id"
        f" WHERE {where} ORDER BY iv.embedding <=> %(v)s, a.id LIMIT 24",
        params,
    ).fetchall()
    return Found(hits, [(r["id"], r["s"]) for r in images if r["s"] >= LOOKS_LIKE])


def rank_assets(found: Found) -> list[dict]:
    """One row per file for the library, joining passage matches and look-alike photos."""
    best: dict[UUID, Hit] = {}
    for h in found.hits:
        if h.score >= RELEVANT:
            best.setdefault(h.asset_id, h)
    out: dict[UUID, dict] = {}
    for ranked in ([(a, h) for a, h in best.items()], [(a, None) for a, _ in found.images]):
        for rank, (asset_id, h) in enumerate(ranked, 1):
            o = out.setdefault(asset_id, {"id": asset_id, "score": 0.0, "match": None, "looks_like": False})
            o["score"] += 1 / (RRF_K + rank)
            if h:
                o["match"] = {"page": h.page, "heading": h.heading, "body": h.body[:280], "source": h.source}
            else:
                o["looks_like"] = True
    return sorted(out.values(), key=lambda o: -o["score"])
