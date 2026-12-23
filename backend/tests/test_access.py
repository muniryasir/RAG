"""What one person may not see must not leak through any route."""

import json
import re

import pytest

from app.main import app

NOTE = b"# Launch plan\n\nThe secret launch code word is marmalade and the launch happens on 4 May 2027.\n"
TEA = b"# Tea plan\n\nThe tea launch code word is bergamot and the tea launch happens on 9 June 2027.\n"


def events(r):
    return [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]


def ask(t, question, **extra):
    r = t.post("/api/ask", json={"question": question, **extra})
    assert r.status_code == 200, r.text
    return events(r)


@pytest.mark.parametrize(
    "who,status", [("admin", 200), ("sea_editor", 200), ("sea_viewer", 200), ("spring_viewer", 404), ("tea_editor", 404), ("nobody", 404)]
)
def test_every_file_route_follows_the_grants(world, who, status):
    a = world.add("plan.md", NOTE)
    t = world.sign_in(who)
    assert t.get(f"/api/assets/{a}").status_code == status
    assert t.get(f"/api/assets/{a}/file").status_code == status
    assert t.get(f"/api/assets/{a}/preview").status_code == 404  # text has no preview; hidden files look the same
    listed = [i["id"] for i in t.get("/api/assets").json()["items"]]
    found = [i["id"] for i in t.get("/api/assets", params={"q": "marmalade launch code word"}).json()["items"]]
    assert listed == found == ([a] if status == 200 else [])


@pytest.mark.parametrize("who", ["sea_viewer", "spring_viewer", "tea_editor", "nobody"])
def test_only_editors_change_files(world, who):
    a = world.add("plan.md", NOTE, project=world.spring)
    t = world.sign_in(who)
    sees = who in ("sea_viewer", "spring_viewer")
    want = 403 if sees else 404
    assert t.put(f"/api/assets/{a}/card", json={"card": "x"}).status_code == want
    assert t.post(f"/api/assets/{a}/move", json={"client_id": str(world.tea)}).status_code == want
    assert t.post(f"/api/assets/{a}/reprocess").status_code == want
    assert t.delete(f"/api/assets/{a}").status_code == want
    if who != "tea_editor":
        assert t.post("/api/assets", files={"file": ("n.md", b"hello there")}, data={"client_id": str(world.sea)}).status_code == 403


def test_project_grant_sees_only_that_project(world):
    inside = world.add("inside.md", NOTE, project=world.spring)
    world.add("outside.md", NOTE.replace(b"marmalade", b"chutney"))
    t = world.sign_in("spring_viewer")
    assert [i["id"] for i in t.get("/api/assets").json()["items"]] == [inside]
    place = t.get("/api/places").json()
    assert [(p["name"], p["role"], p["files"], [x["name"] for x in p["projects"]]) for p in place] == [("Sea Co", None, 1, ["Spring"])]
    text = json.dumps(ask(t, "What is the launch code word?"))
    assert "marmalade" in text and "chutney" not in text


def test_answers_never_use_hidden_files(world):
    world.add("sea.md", NOTE)
    world.add("tea.md", TEA, client=world.tea)
    for who, yes, no in (("sea_viewer", "marmalade", "bergamot"), ("tea_editor", "bergamot", "marmalade")):
        out = json.dumps(ask(world.sign_in(who), "What is the launch code word?"))
        assert yes in out and no not in out
    out = ask(world.sign_in("nobody"), "What is the launch code word?")
    assert out[1]["sources"] == [] and out[1]["trace"]["passages"] == [] and out[-1]["text"].startswith("I couldn't find")


def test_old_answers_are_hidden_when_access_is_removed(world):
    world.add("sea.md", NOTE)
    t = world.sign_in("sea_viewer")
    cv = ask(t, "What is the launch code word?")[0]["conversation_id"]
    assert "marmalade" in t.get(f"/api/conversations/{cv}").text
    admin = world.sign_in("admin")
    assert admin.patch(f"/api/admin/users/{world.users['sea_viewer']}", json={"grants": []}).status_code == 200
    body = t.get(f"/api/conversations/{cv}")
    assert "marmalade" not in body.text and body.json()["messages"][1]["hidden"]


def test_conversations_are_private_even_from_admins(world):
    cv = ask(world.sign_in("sea_viewer"), "Hello?")[0]["conversation_id"]
    for who in ("admin", "tea_editor"):
        t = world.sign_in(who)
        assert t.get(f"/api/conversations/{cv}").status_code == 404
        assert t.delete(f"/api/conversations/{cv}").status_code == 404
        assert t.post("/api/ask", json={"question": "hi", "conversation_id": cv}).status_code == 404
    assert world.sign_in("tea_editor").post("/api/ask", json={"question": "hi", "client_id": str(world.sea)}).status_code == 404


def test_a_project_of_another_client_is_refused(world):
    t = world.sign_in("admin")
    r = t.post("/api/assets", files={"file": ("n.md", b"hello")}, data={"client_id": str(world.tea), "project_id": str(world.spring)})
    assert r.status_code == 403


def test_every_admin_route_needs_an_admin(world):
    t, n = world.sign_in("sea_editor"), 0
    for path, spec in app.openapi()["paths"].items():
        if path.startswith("/api/admin"):
            for method in spec:
                url = re.sub(r"\{\w+\}", str(world.sea), path)
                assert t.request(method, url, json={}).status_code == 403, f"{method} {path}"
                n += 1
    assert n >= 7


def test_suggestions_only_name_files_a_person_can_open(world):
    world.add("sea.md", NOTE)
    world.add("tea.md", TEA, client=world.tea)
    assert "Sea" in world.sign_in("sea_viewer").get("/api/suggestions").text
    assert "Tea" not in world.sign_in("sea_viewer").get("/api/suggestions").text
    assert world.sign_in("nobody").get("/api/suggestions").json() == []
