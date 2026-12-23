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
    assert search._picture("Show me photos with water in them") == "water" and search._picture("Do you have a flower?") == "a flower"


def test_stamped_scan_is_still_read(world, tmp_path):
    """An e-signature adds a line of real text to a scan. That must not hide the scanned contract."""
    from reportlab.pdfgen.canvas import Canvas

    scan = Image.new("RGB", (1240, 1754), "white")
    scan.paste(Image.open(io.BytesIO(_page(FILES / "skerrow-travel/Blue Fathom stock licence (signed scan).pdf"))).resize((1240, 1754)))
    scan.save(tmp_path / "s.png")
    pdf = Canvas(str(tmp_path / "s.pdf"), pagesize=(595, 842))
    pdf.drawImage(str(tmp_path / "s.png"), 0, 0, 595, 842)
    pdf.setFontSize(6)
    pdf.drawString(20, 830, "DocuSign Envelope ID: 7F3A91C2-55D0-4B1E-9C77-02AB1184E9D0 completed on 3 June 2025")
    pdf.save()
    a = world.add("stamped.pdf", (tmp_path / "s.pdf").read_bytes())
    r = world.sign_in("admin").get(f"/api/assets/{a}").json()
    text = " ".join(p["body"] for p in r["passages"])
    assert r["ocr_pages"] == 1 and "31 May 2027" in text and "7F3A91C2" in text


def test_smaller_scan_on_a_page_is_read(tmp_path):
    from reportlab.pdfgen.canvas import Canvas

    (tmp_path / "s.png").write_bytes(_page(FILES / "skerrow-travel/Blue Fathom stock licence (signed scan).pdf"))
    pdf = Canvas(str(tmp_path / "s.pdf"), pagesize=(595, 842))
    pdf.beginForm("scan", 0, 0, 5950, 8420)
    pdf.drawImage(str(tmp_path / "s.png"), 0, 0, 5950, 8420)
    pdf.endForm()
    pdf.scale(0.07, 0.07)
    pdf.doForm("scan")
    pdf.scale(1 / 0.07, 1 / 0.07)
    pdf.drawString(20, 820, "Envelope ID: 7F3A91C2-55D0-4B1E-9C77-02AB1184E9D0 completed")
    pdf.save()
    page = extract.read_pdf(tmp_path / "s.pdf").pages[0]
    assert page.ocr and "31 May 2027" in page.text and "7F3A91C2" in page.text


def test_word_text_boxes_nested_tables_and_deleted_rows(tmp_path):
    import docx
    from docx.oxml import OxmlElement, parse_xml

    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    d = docx.Document()
    box = "<w:txbxContent><w:p><w:r><w:t>Signed by Ann</w:t></w:r></w:p><w:p><w:r><w:t>Fee 500</w:t></w:r></w:p></w:txbxContent>"
    d.add_paragraph("Body.")._p.append(parse_xml(f"<w:r {ns}><w:pict>{box}</w:pict></w:r>"))
    t = d.add_table(rows=2, cols=1)
    t.cell(0, 0).add_table(rows=1, cols=1).cell(0, 0).text = "inner"
    t.cell(1, 0).text = "struck out"
    t.rows[1]._tr.get_or_add_trPr().append(OxmlElement("w:del"))
    d.save(tmp_path / "c.docx")
    text = extract.read_docx(tmp_path / "c.docx").pages[0].text
    assert "Body.\nSigned by Ann\nFee 500" in text and text.count("inner") == 1 and "struck out" not in text


def _page(pdf):
    import pypdfium2

    out = io.BytesIO()
    pypdfium2.PdfDocument(pdf)[0].render(scale=2.2).to_pil().save(out, "PNG")
    return out.getvalue()


def test_word_insertions_content_controls_and_headers_are_read(tmp_path):
    import docx
    from docx.oxml import parse_xml

    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    d = docx.Document()
    p = d.add_paragraph("Fee is ")
    p._p.append(parse_xml(f'<w:ins {ns} w:id="1" w:author="a"><w:r><w:t>nine thousand pounds</w:t></w:r></w:ins>'))
    p._p.append(parse_xml(f'<w:del {ns} w:id="2" w:author="a"><w:r><w:delText>two pounds</w:delText></w:r></w:del>'))
    d.element.body.insert(
        1, parse_xml(f"<w:sdt {ns}><w:sdtContent><w:p><w:r><w:t>Territory: Norway</w:t></w:r></w:p></w:sdtContent></w:sdt>")
    )
    d.sections[0].header.paragraphs[0].text = "Contract 881"
    d.save(tmp_path / "c.docx")
    text = extract.read_docx(tmp_path / "c.docx").pages[0].text
    assert "Fee is nine thousand pounds" in text and "two pounds" not in text
    assert "Territory: Norway" in text and "Contract 881" in text


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252", "utf-16"])
def test_text_encodings(world, encoding):
    a = world.add("price.txt", "The price is £500 at the café.".encode(encoding))
    assert "£500 at the café" in world.sign_in("admin").get(f"/api/assets/{a}").json()["passages"][0]["body"]


def test_search_never_misses_an_exact_word(world):
    a = world.add("brief.docx", (FILES / "skerrow-travel/Spring coast campaign brief.docx").read_bytes())
    b = world.add("licence.pdf", (FILES / "skerrow-travel/Photo licence SKR-014 Halvorsen.pdf").read_bytes())
    t = world.sign_in("sea_viewer")

    def found(q):
        return {i["id"] for i in t.get("/api/assets", params={"q": q}).json()["items"]}

    assert found("television") == {a, b} and found("budget") == {a} and found("Halvorsen") == {b}
    assert t.get("/api/assets", params={"q": "zebra xylophone"}).json()["total"] == 0


def test_a_card_cannot_be_saved_while_the_file_is_read(world):
    a = world.add("plan.md", b"# Plan\n\nWe start in spring.")
    t = world.sign_in("sea_editor")
    card = t.get(f"/api/assets/{a}").json()["card_md"]
    t.post(f"/api/assets/{a}/reprocess")
    assert t.put(f"/api/assets/{a}/card", json={"card": card}).status_code == 409


def test_a_restart_hands_the_file_back(world, monkeypatch):
    from app import db
    from app.ingest import worker

    a = world.add("plan.md", b"# Plan\n\nWe start in spring.", process=False)
    assert str(worker.claim()["id"]) == a
    monkeypatch.setattr(worker, "_current", a)
    monkeypatch.setattr(worker, "_thread", None)
    worker.stop()
    with db.conn() as c:
        assert c.execute("SELECT status, attempts FROM assets").fetchone() == {"status": "queued", "attempts": 0}


def test_previews_made_at_the_same_time(world):
    from concurrent.futures import ThreadPoolExecutor

    a = world.add("scan.pdf", (FILES / "skerrow-travel/Skerrow brand guidelines.pdf").read_bytes())
    t = world.sign_in("sea_viewer")
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: t.get(f"/api/assets/{a}/preview", params={"size": "large"}).status_code, range(8)))
    assert codes == [200] * 8


def test_odd_input_gets_a_clear_refusal(world, monkeypatch):
    a = world.add("plan.md", b"# Plan\n\nWe start in spring.")
    t = world.sign_in("sea_editor")
    assert t.get("/api/assets", params={"q": "a\0b"}).status_code == 422
    assert t.post("/api/ask", json={"question": "a\0b"}).status_code == 422
    for bad in ("a: &a [1]\ntitle: *a", "title: " + "[" * 3000, "title: {a: 1}"):
        assert t.put(f"/api/assets/{a}/card", json={"card": f"---\n{bad}\n---\n"}).status_code == 422
    from app.config import settings

    monkeypatch.setattr(settings, "max_pixels", 1000)
    r = t.post(
        "/api/assets", files={"file": ("a.jpg", (FILES / "larkmere-tea/thyme.jpg").read_bytes())}, data={"client_id": str(world.sea)}
    )
    assert r.status_code == 422 and "pixels" in r.text
