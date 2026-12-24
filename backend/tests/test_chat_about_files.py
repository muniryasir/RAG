"""Conversations that belong to files, projects and clients."""

import pytest
from conftest import FILES
from test_access import NOTE, ask
from test_media import POT, put

TV = "Can we use this in a TV ad in the UK in March 2027?"


@pytest.fixture
def pot(world):
    """A photo with a confirmed contract, and another photo."""
    world.add("white-teapot.jpg", POT.read_bytes(), client=world.tea)
    contract = world.add(
        "Product photography buyout LT-2026-03.pdf",
        (FILES / "larkmere-tea/Product photography buyout LT-2026-03.pdf").read_bytes(),
        client=world.tea,
    )
    t = world.sign_in("tea_editor")
    items = {a["title"]: a["id"] for a in t.get("/api/assets").json()["items"]}
    r = t.get(f"/api/assets/{contract}/rights").json()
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
    body = {k: r["licence"][k] for k in keys} | {"images": [i["id"] for i in r["images"]]}
    assert t.put(f"/api/assets/{contract}/licence", json=body).status_code == 200
    barn = world.add("red-barn.jpg", (FILES / "gablewick-homes/red-barn.jpg").read_bytes(), client=world.tea)
    return t, items["White teapot"], contract, barn


def test_this_means_the_open_file(pot):
    t, teapot, contract, barn = pot
    out = ask(t, TV, asset_ids=[teapot])
    assert out[-1]["text"].startswith("**Yes") and {s["asset_id"] for s in out[1]["sources"]} == {teapot, contract}
    assert "No licence" in ask(t, TV, asset_ids=[barn])[-1]["text"]
    both = ask(t, TV.replace("this", "these"), asset_ids=[teapot, barn])[-1]["text"]
    assert "## White teapot" in both and "## Red barn" in both


def test_naming_another_file_never_gives_a_yes_for_the_open_one(pot):
    t, teapot, _, _ = pot
    for q in ("Can we use the red barn in a TV ad in the UK in March 2027?", "Can we use the barn photo on TV in the UK?"):
        text = ask(t, q, asset_ids=[teapot])[-1]["text"]
        assert not text.startswith("**Yes"), text


def test_answers_stay_inside_the_chosen_files_and_their_contracts(world, pot):
    t, teapot, contract, barn = pot
    note = world.add("plan.md", NOTE, client=world.tea)
    out = ask(t, "Who produced the photographs?", asset_ids=[teapot])
    assert contract in {s["asset_id"] for s in out[1]["sources"]}
    assert {s["asset_id"] for s in out[1]["sources"]} <= {teapot, contract}
    assert note not in {p["asset_id"] for p in out[1]["trace"]["passages"]}
    assert {s["asset_id"] for s in ask(t, "Sum this up", asset_ids=[note])[1]["sources"]} == {note}


def test_a_conversation_is_found_again_at_its_file(pot):
    t, teapot, _, barn = pot
    a = ask(t, TV, asset_ids=[teapot])[0]["conversation_id"]
    b = ask(t, "What is this?", asset_ids=[barn])[0]["conversation_id"]
    both = ask(t, "Are these cleared?", asset_ids=[teapot, barn])[0]["conversation_id"]
    general = ask(t, "marmalade")[0]["conversation_id"]

    def at(asset=None):
        return [x["id"] for x in t.get("/api/conversations", params={"asset_id": asset} if asset else {}).json()]

    assert at(teapot) == [both, a] and at(barn) == [both, b] and at() == [general, both, b, a]
    ask(t, "And on Instagram?", conversation_id=a)
    d = t.get(f"/api/conversations/{a}").json()
    assert at(teapot) == [a, both] and [f["title"] for f in d["files"]] == ["White teapot"] and len(d["messages"]) == 4


def test_a_conversation_never_widens_when_its_file_goes(pot):
    t, _, _, barn = pot
    cv = ask(t, "What is this?", asset_ids=[barn])[0]["conversation_id"]
    put(t, f"/api/assets/{barn}/versions", "new.jpg", (FILES / "skerrow-travel/spring-forest.jpg").read_bytes())
    assert t.get(f"/api/conversations/{cv}").json()["files"][0]["changed"]
    ask(t, "And now?", conversation_id=cv)
    assert not t.get(f"/api/conversations/{cv}").json()["files"][0]["changed"]
    t.delete(f"/api/assets/{barn}")
    d = t.get(f"/api/conversations/{cv}").json()
    assert d["closed"] and d["files"] == [] and all(m["hidden"] for m in d["messages"] if m["role"] == "assistant")
    assert t.post("/api/ask", json={"question": "And now?", "conversation_id": cv}).status_code == 409


def test_chats_about_files_follow_access(world):
    a = world.add("plan.md", NOTE)
    t = world.sign_in("sea_viewer")
    cv = ask(t, "What is planned?", asset_ids=[a])[0]["conversation_id"]
    other = world.sign_in("tea_editor")
    for body in ({"asset_ids": [a]}, {"client_id": str(world.sea)}, {"project_id": str(world.spring)}, {"conversation_id": cv}):
        assert other.post("/api/ask", json={"question": "What?", **body}).status_code == 404
    assert world.sign_in("sea_editor").get("/api/conversations", params={"asset_id": a}).json() == []  # only one's own
    world.sign_in("admin").patch(f"/api/admin/users/{world.users['sea_viewer']}", json={"grants": []})
    d = t.get(f"/api/conversations/{cv}").json()
    assert d["closed"] and d["files"] == []
    assert t.post("/api/ask", json={"question": "What?", "conversation_id": cv}).status_code == 409


def test_a_project_chat_reads_only_the_project(world):
    world.add("plan.md", NOTE)
    inside = world.add("inside.md", NOTE.replace(b"marmalade", b"chutney"), project=world.spring)
    out = ask(world.sign_in("spring_viewer"), "What about the chutney?", project_id=str(world.spring))
    assert {p["asset_id"] for p in out[1]["trace"]["passages"]} == {inside}
