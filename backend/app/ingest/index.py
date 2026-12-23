"""Writes a file's passages and vectors. Card passages can be rebuilt alone, so an edit is searchable at once."""

from .. import models
from .cards import parse
from .chunk import Chunk, split
from .extract import Page


def card_chunks(card: str) -> list[Chunk]:
    meta, body = parse(card)
    lead = [str(meta["title"])]
    if meta.get("tags"):
        lead.append("Tags: " + ", ".join(meta["tags"]))
    if meta.get("file"):
        lead.append(f"File: {meta['file']}")
    chunks = split([Page(None, body)])
    if chunks:
        chunks[0].body = "\n".join(lead) + "\n" + chunks[0].body
        return chunks
    return [Chunk(None, None, "\n".join(lead))]


def embed(chunks: list[Chunk], title: str) -> list:
    # The title and heading travel with each passage: "Territory" alone doesn't say whose contract it is.
    return models.embed_passages([f"{title} | {ch.heading or ''}\n{ch.body}" for ch in chunks]) if chunks else []


def store(c, asset_id, source: str, chunks: list[Chunk], vectors: list) -> None:
    c.execute("DELETE FROM chunks WHERE asset_id = %s AND source = %s", (asset_id, source))
    with c.cursor() as cur:
        cur.executemany(
            "INSERT INTO chunks (asset_id, source, ord, page, heading, body, embedding, at_seconds) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            [(asset_id, source, i, ch.page, ch.heading, ch.body, v, ch.at) for i, (ch, v) in enumerate(zip(chunks, vectors, strict=True))],
        )
