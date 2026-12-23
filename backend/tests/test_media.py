"""Recordings, versions, look-alikes and links for people without an account."""

import io
import json

import pytest
from conftest import FILES
from fastapi.testclient import TestClient
from PIL import Image
from test_access import NOTE, ask

from app import db, storage
from app.ingest import worker
from app.main import app

VIDEO = FILES / "larkmere-tea/Night Harbour teaser rough cut.mp4"
CALL = FILES / "skerrow-travel/Voice message from Priya.mp3"
POT = FILES / "larkmere-tea/white-teapot.jpg"


def put(t, path, name, content, status=201, **data):
    r = t.post(path, files={"file": (name, io.BytesIO(content))}, data=data)
    assert r.status_code == status, r.text
    worker.drain()
    return r.json()


def test_a_video_is_found_by_what_is_said_and_seen(world):
    a = world.add("clip_0007.mp4", VIDEO.read_bytes())
    world.add("other.jpg", (FILES / "skerrow-travel/spring-forest.jpg").read_bytes())
    t = world.sign_in("sea_viewer")
    d = t.get(f"/api/assets/{a}").json()
    assert (d["kind"], d["status"], d["width"]) == ("video", "ready", 960) and 14 < d["duration"] < 20
    assert "just off the boil" in " ".join(p["body"] for p in d["passages"]) and d["passages"][0]["at_seconds"] < 3
    for q in ("teapot", "smoked black tea"):
        assert t.get("/api/assets", params={"q": q}).json()["items"][0]["id"] == a, q
    assert t.get(f"/api/assets/{a}/preview").headers["content-type"] == "image/webp"
    part = t.get(f"/api/assets/{a}/file", params={"inline": True}, headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100 and part.headers["content-type"] == "video/mp4"


def test_a_voice_message_answers_questions_with_its_time(world):
    world.add("msg.mp3", CALL.read_bytes())
    out = ask(world.sign_in("sea_viewer"), "What is the budget for station posters?")
    assert "pounds" in out[-1]["text"] and out[1]["sources"][0]["at"] is not None


def test_a_file_that_only_looks_like_a_recording_is_refused(world):
    t = world.sign_in("admin")
    for name, content in (
        ("a.mp4", b"\0\0\0\x18ftypisom" + b"\0" * 500),
        ("a.mp3", b"ID3" + b"\0" * 500),
        ("a.m3u8", b"#EXTM3U\nfile:///etc/passwd"),
    ):
        put(t, "/api/assets", name, content, 422, client_id=str(world.sea))


def test_versions_keep_everything(world):
    a = world.add("plan.md", NOTE)
    t = world.sign_in("sea_editor")
    card = t.get(f"/api/assets/{a}").json()["card_md"]
    t.put(f"/api/assets/{a}/card", json={"card": card.split("## Summary")[0] + "Check with Ann."})
    put(t, f"/api/assets/{a}/versions", "plan v2.md", NOTE.replace(b"marmalade", b"chutney"))
    d = t.get(f"/api/assets/{a}").json()
    assert (d["version"], d["filename"], [v["version"] for v in d["versions"]]) == (2, "plan v2.md", [1])
    assert "Check with Ann" in d["card_md"]
    assert t.get("/api/assets", params={"q": "marmalade"}).json()["total"] == 0  # the old text is no longer searched
    assert t.get(f"/api/assets/{a}/versions/1/file").content == NOTE
    put(t, f"/api/assets/{a}/versions", "same.md", NOTE.replace(b"marmalade", b"chutney"), 409)
    put(t, f"/api/assets/{a}/versions", "pot.jpg", POT.read_bytes(), 422)
    assert t.post(f"/api/assets/{a}/versions/1/restore").status_code == 201
    worker.drain()
    d = t.get(f"/api/assets/{a}").json()
    assert (d["version"], d["filename"], [v["version"] for v in d["versions"]]) == (3, "plan.md", [2, 1])
    with db.conn() as c:
        keys = [r["storage_key"] for r in c.execute("SELECT storage_key FROM assets UNION SELECT storage_key FROM asset_versions")]
    assert len(keys) == 3 and all(storage.original(k).exists() for k in keys)
    t.delete(f"/api/assets/{a}")
    assert not any(storage.original(k).exists() for k in keys)


def test_a_new_contract_version_has_to_be_confirmed_again(world):
    old = (FILES / "skerrow-travel/Photo licence SKR-014 Halvorsen.pdf").read_bytes()
    a = world.add("licence.pdf", old)
    t = world.sign_in("sea_editor")
    lic = t.get(f"/api/assets/{a}/rights").json()["licence"]
    keys = (
        "kind",
        "licensor",
        "starts",
        "ends",
        "perpetual",
        "exclusive",
        "credit",
        "channels",
        "territories",
        "restrictions",
        "updated_at",
    )
    assert t.put(f"/api/assets/{a}/licence", json={k: lic[k] for k in keys}).status_code == 200
    put(t, f"/api/assets/{a}/versions", "v2.pdf", (FILES / "larkmere-tea/Editorial licence Bee on thistle.pdf").read_bytes())
    new = t.get(f"/api/assets/{a}/rights").json()["licence"]
    assert not new["confirmed"] and new["licensor"].startswith("Wren")


@pytest.mark.parametrize("who,want", [("sea_viewer", 403), ("spring_viewer", 404), ("tea_editor", 404)])
def test_versions_follow_the_grants(world, who, want):
    a = world.add("plan.md", NOTE)
    put(world.sign_in("sea_editor"), f"/api/assets/{a}/versions", "v2.md", NOTE + b"more")
    t = world.sign_in(who)
    put(t, f"/api/assets/{a}/versions", "v3.md", b"hello there", want)
    assert t.post(f"/api/assets/{a}/versions/1/restore").status_code == want
    assert t.get(f"/api/assets/{a}/versions/1/file").status_code == (200 if want == 403 else 404)


def test_look_alikes_only_name_files_a_person_can_open(world):
    a = world.add("pot.jpg", POT.read_bytes())
    small = io.BytesIO()
    Image.open(POT).resize((400, 499)).save(small, "JPEG", quality=60)
    b = world.add("pot-small.jpg", small.getvalue(), client=world.tea)
    world.add("tree.jpg", (FILES / "skerrow-travel/spring-forest.jpg").read_bytes())
    alike = world.sign_in("admin").get(f"/api/assets/{a}").json()["alike"]
    assert [(x["id"], x["same"]) for x in alike] == [(b, False)]
    assert world.sign_in("sea_viewer").get(f"/api/assets/{a}").json()["alike"] == []
    r = put(world.sign_in("sea_editor"), "/api/assets", "again.jpg", POT.read_bytes(), client_id=str(world.sea))
    assert [x["id"] for x in r["same_as"]] == [a]
    assert put(world.sign_in("tea_editor"), "/api/assets", "again.jpg", POT.read_bytes(), client_id=str(world.tea))["same_as"] == []


# Links


@pytest.fixture
def link(world):
    a, b = world.add("pot.jpg", POT.read_bytes()), world.add("plan.md", NOTE)
    t = world.sign_in("sea_editor")
    token = t.post("/api/shares", json={"title": "For Ann", "asset_ids": [a], "days": 7}).json()["token"]
    return a, b, t, token


def test_a_link_shows_only_its_files(world, link):
    a, b, _, token = link
    out = TestClient(app)
    d = out.get(f"/api/share/{token}")
    assert [f["id"] for f in d.json()["files"]] == [a] and d.json()["title"] == "For Ann"
    assert set(d.json()["files"][0]) == {"id", "title", "kind", "mime", "size", "width", "height", "pages", "duration"}
    assert out.get(f"/api/share/{token}/{a}/preview").status_code == 200
    assert out.get(f"/api/share/{token}/{b}/preview").status_code == 404
    assert out.get(f"/api/share/{token}/{a}/file").status_code == 403  # downloads are off
    assert out.get(f"/api/share/{token}/{a}/file", params={"inline": True}).status_code == 403
    assert out.get(f"/api/share/{'x' * 32}").status_code == 404
    assert out.get(f"/api/assets/{a}").status_code == 401


def test_a_link_ends_with_time_removal_or_its_makers_access(world, link):
    a, _, t, token = link
    out, admin = TestClient(app), world.sign_in("admin")

    def works():
        return out.get(f"/api/share/{token}").status_code == 200

    me = f"/api/admin/users/{world.users['sea_editor']}"
    viewer = [{"client_id": str(world.sea), "role": "viewer"}]
    editor = [{"client_id": str(world.sea), "role": "editor"}]
    assert works()
    admin.patch(me, json={"grants": viewer})
    assert not works()
    admin.patch(me, json={"grants": editor})
    assert works()
    admin.post(f"/api/assets/{a}/move", json={"client_id": str(world.tea)})
    assert not works()
    admin.post(f"/api/assets/{a}/move", json={"client_id": str(world.sea)})
    with db.conn() as c:
        c.execute("UPDATE shares SET expires_at = now() - interval '1 second'")
    assert not works()
    with db.conn() as c:
        c.execute("UPDATE shares SET expires_at = now() + interval '1 day'")
    assert works()
    share = t.get("/api/shares").json()[0]
    assert share["views"] == 3 and token not in json.dumps(share)
    assert world.sign_in("sea_viewer").delete(f"/api/shares/{share['id']}").status_code == 404
    assert t.delete(f"/api/shares/{share['id']}").status_code == 200 and not works()


def test_who_can_make_a_link(world, link):
    a = link[0]
    for who in ("sea_viewer", "spring_viewer", "tea_editor"):
        t = world.sign_in(who)
        assert t.post("/api/shares", json={"title": "x", "asset_ids": [a]}).status_code == 403
        assert t.get("/api/shares").json() == []
    assert world.sign_in("sea_editor").post("/api/shares", json={"title": "x", "asset_ids": [a], "days": 400}).status_code == 422


def test_downloads_when_allowed(world, link):
    a, _, t, _ = link
    token = t.post("/api/shares", json={"title": "x", "asset_ids": [a], "download": True}).json()["token"]
    r = TestClient(app).get(f"/api/share/{token}/{a}/file")
    assert r.content == POT.read_bytes() and r.headers["content-disposition"].startswith("attachment")
