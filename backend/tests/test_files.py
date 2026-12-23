import io

import pytest
from conftest import FILES
from PIL import Image

from app import search
from app.ingest import cards, extract
from app.ingest.chunk import split
from app.ingest.extract import Page


def test_contract_clauses_stay_whole():
    chunks = split([Page(1, "LICENCE\n1. Media\n1.1 Web only.\n1.2 No television.\n2. Term\nEnds on 28 February 2027.\nMore text here.")])
    assert [(c.heading, c.page) for c in chunks] == [("1. Media", 1), ("2. Term", 1)]
    assert chunks[0].body == "LICENCE\n\n1.1 Web only.\n\n1.2 No television."


def test_long_text_is_cut_between_sentences_and_nothing_is_lost():
    words = [f"Sentence number {i} has exactly seven words." for i in range(200)]
    chunks = split([Page(None, " ".join(words))])
    assert all(len(c.body.split()) <= 240 for c in chunks)
    assert " ".join(c.body for c in chunks).split() == " ".join(words).split()
    assert len(split([Page(None, "x " * 5000)])) > 10
    assert split([Page(None, "")]) == []


def test_scanned_pdf_is_read_with_ocr(world):
    a = world.add("scan.pdf", (FILES / "skerrow-travel/Blue Fathom stock licence (signed scan).pdf").read_bytes())
    r = world.sign_in("sea_viewer").get(f"/api/assets/{a}").json()
    assert (r["status"], r["pages"], r["ocr_pages"]) == ("ready", 1, 1)
    text = " ".join(p["body"] for p in r["passages"])
    assert "1 June 2025 to 31 May 2027" in text and "alcohol, tobacco or gambling" in text


def test_word_tables_and_headings_are_kept(world):
    a = world.add("codes.docx", (FILES / "larkmere-tea/Autumn range copy and codes.docx").read_bytes())
    r = world.sign_in("admin").get(f"/api/assets/{a}").json()
    products = next(p for p in r["passages"] if p["heading"] == "Products")
    assert "LT-207 | Chicory & Oat | 20 bags | None" in products["body"]


def test_photo_is_found_by_what_it_shows(world):
    a = world.add("DSC_0042.jpg", (FILES / "larkmere-tea/white-teapot.jpg").read_bytes())
    b = world.add("DSC_0043.jpg", (FILES / "skerrow-travel/spring-forest.jpg").read_bytes())
    t = world.sign_in("sea_viewer")
    assert t.get("/api/assets", params={"q": "teapot"}).json()["items"][0]["id"] == a
    assert t.get("/api/assets", params={"q": "trees in a wood"}).json()["items"][0]["id"] == b
    p = t.get(f"/api/assets/{a}/preview")
    assert p.headers["content-type"] == "image/webp" and Image.open(io.BytesIO(p.content)).size[0] <= 900


@pytest.mark.parametrize(
    "name,content",
    [
        ("a.jpg", b"not a picture"),
        ("a.exe", b"MZ\0\0"),
        ("a.txt", b"a\0b"),
        ("a.md", b""),
        ("a.svg", b"<svg onload='x()'/>"),
        ("a.html", b"<script>x()</script>"),
    ],
)
def test_unusable_files_are_refused(world, name, content):
    r = world.sign_in("admin").post("/api/assets", files={"file": (name, content)}, data={"client_id": str(world.sea)})
    assert r.status_code == 422, r.text
    assert world.sign_in("admin").get("/api/assets").json()["total"] == 0


def test_damaged_pdf_fails_with_a_reason(world):
    a = world.add("broken.pdf", b"%PDF-1.7 nonsense")
    r = world.sign_in("admin").get(f"/api/assets/{a}").json()
    assert r["status"] == "failed" and "damaged" in r["error"]


def test_type_comes_from_the_content_and_text_never_opens_inline(world):
    a = world.add('page".txt', b"<script>alert(1)</script> hello world")
    r = world.sign_in("admin").get(f"/api/assets/{a}/file", params={"inline": True})
    assert r.headers["content-type"].startswith("text/plain") and r.headers["content-disposition"].startswith("attachment")
    assert r.headers["x-content-type-options"] == "nosniff"


def test_editing_a_card(world):
    a = world.add("plan.md", b"# Plan\n\nWe start in spring.")
    t = world.sign_in("sea_editor")
    card = t.get(f"/api/assets/{a}").json()["card_md"]
    assert t.put(f"/api/assets/{a}/card", json={"card": "no front matter"}).status_code == 422
    assert t.put(f"/api/assets/{a}/card", json={"card": "---\ntitle: [\n---\n"}).status_code == 422
    new = (
        card.replace("title: Plan", "title: Zephyr rollout")
        .replace("client: Sea Co", "client: Tea Co")
        .replace("tags: []", "tags: [Kites, kites, wind]")
    )
    r = t.put(f"/api/assets/{a}/card", json={"card": new + "\nThe mascot is a pelican."}).json()
    assert (r["title"], r["tags"]) == ("Zephyr rollout", ["kites", "wind"]) and "client: Sea Co" in r["card_md"]
    assert t.get("/api/assets", params={"q": "pelican mascot"}).json()["items"][0]["id"] == a
    # Reading the file again keeps what the person wrote.
    from app.ingest import worker

    t.post(f"/api/assets/{a}/reprocess")
    worker.drain()
    assert "pelican" in t.get(f"/api/assets/{a}").json()["card_md"]


def test_moving_a_file_moves_its_access(world):
    a = world.add("plan.md", b"# Plan\n\nWe start in spring.")
    assert world.sign_in("sea_editor").post(f"/api/assets/{a}/move", json={"client_id": str(world.tea)}).status_code == 403
    assert world.sign_in("admin").post(f"/api/assets/{a}/move", json={"client_id": str(world.tea)}).status_code == 200
    assert world.sign_in("sea_viewer").get(f"/api/assets/{a}").status_code == 404
    assert "client: Tea Co" in world.sign_in("tea_editor").get(f"/api/assets/{a}").json()["card_md"]


def test_deleting_removes_the_file_from_disk(world):
    from app import db, storage

    a = world.add("pic.jpg", (FILES / "larkmere-tea/thyme.jpg").read_bytes())
    with db.conn() as c:
        key = c.execute("SELECT storage_key FROM assets").fetchone()["storage_key"]
    assert storage.original(key).exists() and storage.preview(key).exists()
    assert world.sign_in("sea_editor").delete(f"/api/assets/{a}").status_code == 200
    assert not storage.original(key).exists() and not storage.preview(key).exists()


def test_card_tags_and_yaml_round_trip():
    assert cards.clean_tags("Sea,  sea , Blue  Sky,") == ["sea", "blue sky"]
    meta, body = cards.parse("---\r\ntitle: 'A: b'\r\n---\r\nHi")
    assert meta["title"] == "A: b" and body == "Hi"
    assert extract.IMAGE_TYPES and search.RELEVANT > search.SUPPORTING
