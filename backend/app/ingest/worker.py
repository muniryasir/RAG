"""Processes uploads in the background. The queue is the assets table, so nothing is lost on a restart."""

import logging
import threading

from .. import models, storage
from ..db import conn
from ..rights import store
from . import cards, extract, index
from .chunk import split

log = logging.getLogger("rightshelf.worker")
MAX_ATTEMPTS = 3
LEASE = "2 minutes"  # a file whose worker is silent for this long goes to another one
_wake, _stop = threading.Event(), threading.Event()
_thread: threading.Thread | None = None
_current = None  # the file being read now


def wake() -> None:
    _wake.set()


def claim() -> dict | None:
    """Takes the oldest waiting file, or one whose worker died part-way. Recordings go last, because they take minutes."""
    with conn() as c:
        c.execute(
            "UPDATE assets SET status = 'failed', error = 'Processing stopped several times on this file.'"
            f" WHERE status = 'processing' AND claimed_at < now() - interval '{LEASE}' AND attempts >= %s",
            (MAX_ATTEMPTS,),
        )
        row = c.execute(
            "UPDATE assets SET status = 'processing', claimed_at = now(), attempts = attempts + 1 WHERE id = ("
            "  SELECT id FROM assets WHERE status = 'queued'"
            f"     OR (status = 'processing' AND claimed_at < now() - interval '{LEASE}')"
            "  ORDER BY kind IN ('video', 'audio'), created_at LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING id"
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
    looks = None
    if asset["kind"] == "image":
        got.views, looks = [(None, models.embed_image(str(thumb)))], extract.fingerprint(thumb)

    card, tags = asset["card_md"], asset["tags"]
    if not asset["card_edited"]:  # never overwrite what a person wrote
        about, found = cards.describe(asset["kind"], got, thumb.read_bytes() if has_preview else None)
        tags = cards.clean_tags([*asset["tags"], *found])
        words = got.pages[0].text if asset["kind"] == "image" and got.pages else ""
        card = cards.write(asset, about, tags, words)
    elif card:
        card = cards.edited(asset, card)[0]  # its text stays, and the file name follows the new version
    card_chunks = index.card_chunks(card)
    card_vectors = index.embed(card_chunks, asset["title"])
    doc_chunks = split(got.pages) if asset["kind"] == "document" else got.spoken
    doc_vectors = index.embed(doc_chunks, asset["title"])
    contract = store.draft(asset["title"], [vars(ch) for ch in doc_chunks]) if asset["kind"] == "document" else None

    with conn() as c:
        # Skip if someone deleted the file while it was being read. Cards can't be edited until it is ready.
        if not c.execute("SELECT 1 FROM assets WHERE id = %s FOR UPDATE", (asset["id"],)).fetchone():
            return
        index.store(c, asset["id"], "document", doc_chunks, doc_vectors)
        index.store(c, asset["id"], "card", card_chunks, card_vectors)
        c.execute("DELETE FROM image_vectors WHERE asset_id = %s", (asset["id"],))
        with c.cursor() as cur:
            cur.executemany(
                "INSERT INTO image_vectors (asset_id, embedding, at_seconds) VALUES (%s, %s, %s)",
                [(asset["id"], v, at) for at, v in got.views],
            )
        if asset["kind"] == "document":
            store.save_draft(c, asset["id"], contract)
        c.execute(
            "UPDATE assets SET status = 'ready', error = NULL, card_md = %s, tags = %s, width = %s, height = %s,"
            " pages = %s, ocr_pages = %s, duration = %s, looks = %s, updated_at = now(),"
            " card_version = CASE WHEN card_edited THEN card_version ELSE version END WHERE id = %s",
            (card, tags, got.width, got.height, got.page_count, sum(p.ocr for p in got.pages), got.duration, looks, asset["id"]),
        )
        store.link(c, c.execute("SELECT client_id FROM assets WHERE id = %s", (asset["id"],)).fetchone()["client_id"])


def _renew(asset_id, done: threading.Event) -> None:
    """Keeps the claim alive during a long file."""
    while not done.wait(30):
        with conn() as c:
            c.execute("UPDATE assets SET claimed_at = now() WHERE id = %s AND status = 'processing'", (asset_id,))


def run_one() -> bool:
    global _current
    asset = claim()
    if not asset:
        return False
    _current, done = asset["id"], threading.Event()
    threading.Thread(target=_renew, args=(asset["id"], done), daemon=True).start()
    try:
        process(asset)
    except Exception as e:
        known = isinstance(e, extract.Unreadable)
        if not known:
            log.exception("Could not process asset %s", asset["id"])
        final = known or asset["attempts"] >= MAX_ATTEMPTS
        error = str(e) if known else "This file couldn't be processed." if final else None
        with conn() as c:
            c.execute("UPDATE assets SET status = %s, error = %s WHERE id = %s", ("failed" if final else "queued", error, asset["id"]))
    finally:
        done.set()
        _current = None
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


def start() -> None:
    global _thread
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="worker", daemon=True)
    _thread.start()


def stop() -> None:
    """Finishes the current file if that takes a few seconds. Otherwise hands it back, so a restart picks it up at once."""
    _stop.set()
    _wake.set()
    if _thread:
        _thread.join(5)
    if left := _current:
        with conn() as c:
            c.execute(
                "UPDATE assets SET status = 'queued', attempts = greatest(attempts - 1, 0) WHERE id = %s AND status = 'processing'", (left,)
            )
