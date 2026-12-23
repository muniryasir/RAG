"""Usage rights: what is read from contracts, the yes/no decision, and who may see and change it."""

import json
from datetime import date, timedelta

import pytest
from conftest import FILES
from test_access import ask

from app.auth import User
from app.rights import check, question, reading, store

BAY = "skerrow-travel/bay-from-the-ridge.jpg"
CONTRACT = "skerrow-travel/Photo licence SKR-014 Halvorsen.pdf"


def licence(**change):
    channels = dict.fromkeys(reading.CHANNELS, "no") | {"website": "yes", "outdoor": "ask"}
    base = {"document_id": "d", "title": "Doc", "kind": "licence", "starts": date(2026, 1, 1), "ends": date(2027, 1, 31)}
    base |= {"perpetual": False, "channels": channels, "territories": ["United Kingdom"], "restrictions": "", "credit": None}
    return base | {"evidence": {}, "confirmed_at": "yes"} | change


def verdict(*licences, channel="website", territory="United Kingdom", start=date(2026, 6, 1), end=None, hidden=0):
    return check.check(list(licences), hidden, channel, territory, start, end).verdict


def test_the_decision():
    assert verdict(licence()) == "yes"
    assert verdict() == "none" and verdict(hidden=1) == "ask"
    assert verdict(licence(), channel="tv") == "no" and verdict(licence(), channel="outdoor") == "ask"
    assert verdict(licence(), territory="Ireland") == "no" and verdict(licence(territories=["Worldwide"]), territory="Ireland") == "yes"
    assert verdict(licence(territories=[])) == "ask" and verdict(licence(ends=None)) == "ask"
    assert verdict(licence(ends=None, perpetual=True), start=date(2050, 1, 1)) == "yes"
    assert verdict(licence(confirmed_at=None)) == "ask" and verdict(licence(confirmed_at=None), channel="tv") == "no"


def test_the_whole_period_has_to_fit():
    assert verdict(licence(), start=date(2027, 1, 31)) == "yes"
    assert verdict(licence(), start=date(2027, 2, 1)) == "no"
    assert verdict(licence(), start=date(2027, 1, 1), end=date(2027, 2, 1)) == "no"
    assert verdict(licence(), start=date(2025, 12, 31)) == "no"


def test_several_contracts():
    wide = licence(channels=dict.fromkeys(reading.CHANNELS, "yes"))
    release = licence(kind="release", territories=[])
    assert verdict(licence(), wide, channel="tv") == "yes"  # one licence that allows it is enough
    assert verdict(wide, release, channel="tv") == "no"  # but the owner's consent has to allow it too
    assert verdict(wide, release) == "yes"
    assert verdict(release) == "ask"  # consent isn't a licence from the photographer
    assert verdict(licence(), hidden=1) == "ask"


def test_the_mark_on_a_photo():
    today = date(2026, 6, 1)

    def mark(*x, hidden=0):
        return check.status(list(x), hidden, today)["state"]

    assert mark() == "none" and mark(hidden=1) == "hidden" and mark(licence()) == "active"
    assert mark(licence(ends=today + timedelta(days=60))) == "soon" and mark(licence(ends=today)) == "soon"
    assert mark(licence(ends=today - timedelta(days=1))) == "expired" and mark(licence(starts=date(2026, 7, 1))) == "upcoming"
    assert mark(licence(confirmed_at=None)) == "draft"
    assert mark(licence(ends=None, perpetual=True)) == "active"
    assert mark(licence(), licence(kind="release", ends=today - timedelta(days=1))) == "expired"


@pytest.mark.parametrize(
    "text,want",
    [
        ("The term runs from 1 March 2026 to 28 February 2027.", (date(2026, 3, 1), date(2027, 2, 28))),
        ("Valid from March 1st, 2026 until February 28, 2027.", (date(2026, 3, 1), date(2027, 2, 28))),
        ("This licence starts on 2026-03-01 and expires on 2027-02-28.", (date(2026, 3, 1), date(2027, 2, 28))),
        ("The licence expires on 31 December 2026.", (None, date(2026, 12, 31))),
    ],
)
def test_terms_in_different_words(text, want):
    r = reading.read("Licence", [{"page": 1, "heading": "4. Term", "body": text}])
    assert (r.starts, r.ends) == want and r.evidence["term"]["quote"] == text


@pytest.mark.parametrize(
    "text,yes,no,ask",
    [
        ("The images may be used on the website and in brochures.", {"website", "print"}, {"tv", "outdoor"}, set()),
        ("All media except television.", {"website", "outdoor", "radio"}, {"tv"}, set()),
        ("Use on the website. Billboards need prior written consent.", {"website"}, {"tv"}, {"outdoor"}),
        ("The image may not be used in advertising. It may be used on social media.", {"social"}, {"tv", "outdoor", "cinema"}, set()),
        ("Website and print, but not packaging.", {"website", "print"}, {"packaging", "tv"}, set()),
        ("Any media, for the term of this licence.", set(reading.CHANNELS), set(), set()),
    ],
)
def test_channels_in_different_words(text, yes, no, ask):
    r = reading.read("Licence", [{"page": None, "heading": "2. Permitted use", "body": text}])
    got = {v: {k for k, x in r.channels.items() if x == v} for v in ("yes", "no", "ask")}
    assert yes <= got["yes"] and no <= got["no"] and ask <= got["ask"]


def test_demo_contract_is_read_and_linked(world):
    image = world.add("bay-from-the-ridge.jpg", (FILES / BAY).read_bytes())
    doc = world.add("licence.pdf", (FILES / CONTRACT).read_bytes())
    t = world.sign_in("sea_viewer")
    lic = t.get(f"/api/assets/{doc}/rights").json()["licence"]
    assert (lic["licensor"], lic["starts"], lic["ends"]) == ("Ines Halvorsen Photography", "2026-03-01", "2027-02-28")
    assert lic["territories"] == ["United Kingdom", "Ireland"] and lic["credit"] == "Photo: Ines Halvorsen" and lic["exclusive"] is False
    assert lic["channels"]["website"] == "yes" and lic["channels"]["tv"] == "no" and not lic["confirmed"]
    r = t.get(f"/api/assets/{image}/rights").json()
    assert r["status"]["state"] in ("draft", "expired") and r["licences"][0]["document_id"] == doc
    assert next(i for i in t.get("/api/assets").json()["items"] if i["id"] == image)["rights"] == r["status"]


def test_an_image_added_after_its_contract_is_linked(world):
    doc = world.add("licence.pdf", (FILES / CONTRACT).read_bytes())
    world.add("bay-from-the-ridge.jpg", (FILES / BAY).read_bytes())
    assert [i["title"] for i in world.sign_in("sea_viewer").get(f"/api/assets/{doc}/rights").json()["images"]] == ["Bay from the ridge"]


@pytest.fixture
def pair(world):
    image = world.add("bay-from-the-ridge.jpg", (FILES / BAY).read_bytes(), project=world.spring)
    return image, world.add("licence.pdf", (FILES / CONTRACT).read_bytes())  # the contract is outside the project


def body(t, doc, **change):
    lic = t.get(f"/api/assets/{doc}/rights").json()["licence"]
    keys = ("kind", "licensor", "starts", "ends", "perpetual", "exclusive", "credit", "channels", "territories", "restrictions")
    return {k: lic[k] for k in keys} | change


def test_a_hidden_contract_is_mentioned_but_never_shown(world, pair):
    image, doc = pair
    t = world.sign_in("spring_viewer")
    r = t.get(f"/api/assets/{image}/rights")
    assert r.json() == {"status": {"state": "hidden", "until": None}, "licences": [], "hidden": 1}
    c = t.post(f"/api/assets/{image}/rights/check", json={"channel": "tv"})
    assert c.json()["verdict"] == "ask"
    out = json.dumps([c.json(), ask(t, "Can we use the bay photo on TV?"), t.get("/api/rights").json(), t.get("/api/assets").json()])
    assert "Halvorsen" not in out and "2027-02-28" not in out and doc not in out
    assert t.get(f"/api/assets/{doc}/rights").status_code == 404


def test_only_editors_change_rights(world, pair):
    image, doc = pair
    good = body(world.sign_in("admin"), doc)
    for who, want in (("sea_viewer", 403), ("spring_viewer", 404), ("tea_editor", 404)):
        t = world.sign_in(who)
        assert t.put(f"/api/assets/{doc}/licence", json=good).status_code == want
        assert t.post(f"/api/assets/{doc}/licence/read").status_code == want
        assert t.delete(f"/api/assets/{doc}/licence").status_code == want
        assert t.post(f"/api/assets/{doc}/licence/images", json={"asset_id": image, "linked": False}).status_code == want


def test_confirming_counts_and_survives_a_new_reading(world, pair):
    from app.ingest import worker

    image, doc = pair
    t = world.sign_in("sea_editor")
    far = f"{date.today().year + 5}-01-01"
    assert t.put(f"/api/assets/{doc}/licence", json=body(t, doc, ends="2020-01-01")).status_code == 422
    assert t.put(f"/api/assets/{doc}/licence", json=body(t, doc, starts="2020-01-01", ends=far)).status_code == 200
    r = t.get(f"/api/assets/{image}/rights").json()
    assert r["status"] == {"state": "active", "until": far} and "term" not in r["licences"][0]["evidence"]
    yes = t.post(f"/api/assets/{image}/rights/check", json={"channel": "website", "territory": "UK"}).json()
    assert yes["verdict"] == "yes" and any(n["text"].startswith("Credit") for n in yes["notes"])
    t.post(f"/api/assets/{doc}/reprocess")
    worker.drain()
    assert t.get(f"/api/assets/{image}/rights").json()["status"]["state"] == "active"
    assert t.post(f"/api/assets/{doc}/licence/read").status_code == 200  # asked for: back to a draft
    assert not t.get(f"/api/assets/{doc}/rights").json()["licence"]["confirmed"]


def test_removed_links_and_dismissed_contracts_stay_that_way(world, pair):
    from app.ingest import worker

    image, doc = pair
    t = world.sign_in("sea_editor")
    assert t.post(f"/api/assets/{doc}/licence/images", json={"asset_id": image, "linked": False}).status_code == 200
    t.post(f"/api/assets/{image}/reprocess")
    worker.drain()
    assert t.get(f"/api/assets/{image}/rights").json()["status"]["state"] == "none"
    t.post(f"/api/assets/{doc}/licence/images", json={"asset_id": image, "linked": True})
    assert t.delete(f"/api/assets/{doc}/licence").status_code == 200
    t.post(f"/api/assets/{doc}/reprocess")
    worker.drain()
    assert t.get(f"/api/assets/{image}/rights").json()["status"]["state"] == "none"


def test_moving_an_image_to_another_client_drops_its_licence(world, pair):
    image, doc = pair
    t = world.sign_in("admin")
    assert t.post(f"/api/assets/{image}/move", json={"client_id": str(world.tea)}).status_code == 200
    assert t.get(f"/api/assets/{image}/rights").json()["status"]["state"] == "none"
    assert t.post(f"/api/assets/{doc}/licence/images", json={"asset_id": image, "linked": True}).status_code == 422


def test_questions_are_understood():
    today = date(2026, 12, 24)
    u = question.use("Can we use the bay photo in a TV ad in the UK next March?", today)
    assert (u.channels, u.territory, u.start, u.end) == (["tv"], "United Kingdom", date(2027, 3, 1), date(2027, 3, 31))
    assert not question.use("may we use it on billboards", today).dated
    assert question.use("in May", today).start == date(2027, 5, 1)
    assert question.use("can we show us the bay", today).territory is None
    for q in ("Can I put the blue door on a billboard?", "Is the teapot cleared for packaging?", "When does the bay licence expire?"):
        assert question.about_rights(q), q
    for q in (
        "Show me the bay photo",
        "What colour are the buttons?",
        "What is the licence fee for the bay photo?",
        "Can we crop the bay photo?",
    ):
        assert not question.about_rights(q), q


def test_rights_answers_in_chat(world):
    world.add("bay-from-the-ridge.jpg", (FILES / BAY).read_bytes())
    world.add("licence.pdf", (FILES / CONTRACT).read_bytes())
    world.add("sunflower.jpg", (FILES / "larkmere-tea/sunflower.jpg").read_bytes())
    t = world.sign_in("sea_viewer")
    out = ask(t, "Can we use the bay photo in a TV ad in the UK in January 2027?")[-1]
    assert out["engine"] == "rules" and out["text"].startswith("**No") and "Television" in out["text"] and "not included" in out["text"]
    assert not out["unsupported"] and len(out["used"]) >= 2
    assert "No licence is on file" in ask(t, "Is the sunflower cleared for packaging?")[-1]["text"]
    assert ask(t, "What is the fee in the Halvorsen licence?")[-1]["engine"] == "offline"


def test_a_model_reading_needs_the_contracts_own_words(monkeypatch):
    passages = [
        {"page": 1, "heading": "1. Use", "body": "The image may be used on the website."},
        {"page": 2, "heading": "2. Term", "body": "Ends on 28 February\n2027."},
    ]
    reply = {
        "kind": "licence", "starts": None, "ends": "2030-01-01", "territories": ["Worldwide"], "channels": {"website": "yes", "tv": "yes"},
        "quotes": {"term": "the licence runs until 2030", "territories": "worldwide use", "channel:website": "used on the website"},
    }  # fmt: skip
    monkeypatch.setattr(store.engines, "name", lambda: "anthropic")
    monkeypatch.setattr(store.engines, "label", lambda: "m")
    monkeypatch.setattr(store.engines, "ask", lambda *a, **k: "Here it is:\n" + json.dumps(reply))
    r, engine = store.draft("Licence", passages, force=True)
    assert engine == "m" and r.ends == date(2027, 2, 28) and r.territories == []
    assert r.channels["website"] == "yes" and r.channels["tv"] == "ask"
    monkeypatch.setattr(store.engines, "ask", lambda *a, **k: "I can't do that.")
    assert store.draft("Licence", passages, force=True)[1] == "rules"
    assert User
