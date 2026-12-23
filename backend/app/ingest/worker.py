"""Processes uploads in the background. The queue is the assets table, so nothing is lost on a restart."""

import logging
import threading

from .. import models, storage
from ..db import conn
from . import cards, extract, index
from .chunk import split

log = logging.getLogger("rightshelf.worker")
MAX_ATTEMPTS = 3
_wake, _stop = threading.Event(), threading.Event()


def wake() -> None:
    _wake.set()


def claim() -> dict | None:
    """Takes the oldest waiting file, or one whose worker died part-way. Safe with several workers."""
    with conn() as c:
        c.execute(
            "UPDATE assets SET status = 'failed', error = 'Processing stopped several times on this file.'"
            " WHERE status = 'processing' AND claimed_at < now() - interval '15 minutes' AND attempts >= %s",
            (MAX_ATTEMPTS,),
        )
        row = c.execute(
            "UPDATE assets SET status = 'processing', claimed_at = now(), attempts = attempts + 1 WHERE id = ("
            "  SELECT id FROM assets WHERE status = 'queued'"
            "     OR (status = 'processing' AND claimed_at < now() - interval '15 minutes')"
            "  ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING id"
        ).fetchone()
        return (
            row
            and c.execute(
                "SELECT a.*, cl.name AS client, pr.name AS project FROM assets a JOIN clients cl ON cl.id = a.client_id"
                " LEFT JOIN projects pr ON pr.id = a.project_id WHERE a.id = %s",
                (row["id"],),
            ).fetchone()
        )


def process(asset: dict) -> None:
    path = storage.original(asset["storage_key"])
    got = extract.read(path, asset["kind"], asset["mime"])
    thumb = storage.preview(asset["storage_key"])
    has_preview = extract.make_preview(path, asset["mime"], thumb)
    vector = models.embed_image(str(thumb)) if asset["kind"] == "image" else None

    card, tags = asset["card_md"], asset["tags"]
    if not asset["card_edited"]:  # never overwrite what a person wrote
        about, found = cards.describe(asset["kind"], got, vector, thumb.read_bytes() if has_preview else None)
        tags = cards.clean_tags([*asset["tags"], *found])
        words = got.pages[0].text if asset["kind"] == "image" and got.pages else ""
        card = cards.write(asset, about, tags, words)
    card_chunks = index.card_chunks(card)
    card_vectors = index.embed(card_chunks, asset["title"])
    doc_chunks = split(got.pages) if asset["kind"] == "document" else []
    doc_vectors = index.embed(doc_chunks, asset["title"])

    with conn() as c:
        # Skip if someone edited or deleted the file while it was being read.
        if not c.execute("SELECT 1 FROM assets WHERE id = %s FOR UPDATE", (asset["id"],)).fetchone():
            return
        index.store(c, asset["id"], "document", doc_chunks, doc_vectors)
        index.store(c, asset["id"], "card", card_chunks, card_vectors)
        if vector is not None:
            c.execute(
                "INSERT INTO image_vectors VALUES (%s, %s) ON CONFLICT (asset_id) DO UPDATE SET embedding = excluded.embedding",
                (asset["id"], vector),
            )
        c.execute(
            "UPDATE assets SET status = 'ready', error = NULL, card_md = %s, tags = %s, width = %s, height = %s,"
            " pages = %s, ocr_pages = %s, updated_at = now() WHERE id = %s",
            (card, tags, got.width, got.height, got.page_count, sum(p.ocr for p in got.pages), asset["id"]),
        )


def run_one() -> bool:
    asset = claim()
    if not asset:
        return False
    try:
        process(asset)
    except Exception as e:
        known = isinstance(e, extract.Unreadable)
        if not known:
            log.exception("Could not process asset %s", asset["id"])
        final = known or asset["attempts"] >= MAX_ATTEMPTS
        with conn() as c:
            c.execute(
                "UPDATE assets SET status = %s, error = %s WHERE id = %s",
                (
                    "failed" if final else "queued",
                    str(e) if known else "This file couldn't be processed." if final else None,
                    asset["id"],
                ),
            )
    return True


def drain() -> None:
    while run_one():
        pass


def _loop() -> None:
    while not _stop.is_set():
        try:
            if run_one():
                continue
        except Exception:
            log.exception("The worker hit an error and will try again")
        _wake.wait(5)
        _wake.clear()


def start() -> threading.Thread:
    _stop.clear()
    t = threading.Thread(target=_loop, name="worker", daemon=True)
    t.start()
    return t


def stop() -> None:
    _stop.set()
    _wake.set()
