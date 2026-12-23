"""Usage rights: what is read from contracts, the yes/no decision, and who may see and change it."""

import json
from datetime import date, timedelta

import pytest
from conftest import FILES
from test_access import ask

from app import db
from app.rights import check, places, question, reading, store

BAY = "skerrow-travel/bay-from-the-ridge.jpg"
CONTRACT = "skerrow-travel/Photo licence SKR-014 Halvorsen.pdf"


def licence(**change):
    channels = dict.fromkeys(reading.CHANNELS, "no") | {"website": "yes", "outdoor": "ask"}
    base = {"document_id": "d", "title": "Doc", "kind": "licence", "starts": date(2026, 1, 1), "ends": date(2027, 1, 31)}
    base |= {
        "perpetual": False,
        "channels": channels,
        "territories": ["United Kingdom"],
        "excluded": [],
        "restrictions": "",
        "credit": None,
        "approved": True,
    }
    return base | {"evidence": {}, "confirmed_at": "yes"} | change


def verdict(*licences, channel="website", territory="United Kingdom", start=date(2026, 6, 1), end=None, hidden=0, unclear=""):
    return check.check(list(licences), hidden, channel, [territory] if territory else [], start, end, unclear).verdict


def test_the_decision():
    assert verdict(licence()) == "yes"
    assert verdict() == "none" and verdict(hidden=1) == "ask"
    assert verdict(licence(), channel="tv") == "no" and verdict(licence(), channel="outdoor") == "ask"
    assert verdict(licence(), territory="Ireland") == "no" and verdict(licence(territories=["Worldwide"]), territory="Ireland") == "yes"
    assert verdict(licence(territories=[])) == "ask" and verdict(licence(ends=None)) == "ask"
    assert verdict(licence(ends=None, perpetual=True), start=date(2050, 1, 1)) == "yes"
    assert verdict(licence(approved=False)) == "ask" and verdict(licence(), unclear="on T-shirts") == "ask"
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
    assert mark(licence(ends=None, perpetual=True)) == "active" and mark(licence(ends=None)) == "unclear"
    assert mark(licence(approved=False)) == "draft" and mark(licence(), hidden=1) == "unclear"
    assert mark(licence(), licence(kind="release", starts=date(2026, 9, 1))) == "upcoming"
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
        "excluded",
        "restrictions",
        "updated_at",
    )
    return {k: lic[k] for k in keys} | {"images": [i["id"] for i in t.get(f"/api/assets/{doc}/rights").json()["images"]]} | change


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
    assert (u.channels, u.territories, u.start, u.end) == (["tv"], ["United Kingdom"], date(2027, 3, 1), date(2027, 3, 31))
    assert not question.use("may we use it on billboards", today).dated
    assert question.use("in May", today).start == date(2027, 5, 1)
    assert question.use("can we show us the bay", today).territories == []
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


def test_a_model_reading_needs_quotes_that_say_so(monkeypatch):
    passages = [
        {"page": 1, "heading": "1. Use", "body": "The image may be used for the website only. It must not appear near alcohol brands."},
        {"page": 2, "heading": "2. Term", "body": "It ends on 28 February\n2027. Germany and Poland."},
    ]
    reply = {
        "starts": None, "ends": "2035-01-01", "territories": ["Worldwide"], "channels": {"website": "yes", "tv": "yes", "print": "yes"},
        "restrictions": ["It must not appear near alcohol brands.", "Only on Sundays."],
        "quotes": {"term": "ends on 28 February 2027", "territories": "website", "channel:tv": "website only", "channel:print": "in print"},
    }  # fmt: skip
    monkeypatch.setattr(store.engines, "name", lambda: "anthropic")
    monkeypatch.setattr(store.engines, "label", lambda: "m")
    monkeypatch.setattr(store.engines, "ask", lambda *a, **k: "Here it is:\n" + json.dumps(reply))
    r, engine = store.draft("Licence", passages, force=True)
    assert engine == "m" and r.ends == date(2027, 2, 28) and "Worldwide" not in r.territories
    assert (r.channels["website"], r.channels["tv"], r.channels["print"]) == ("yes", "ask", "ask")
    assert "alcohol" in r.restrictions and "Sundays" not in r.restrictions
    reply |= {"territories": ["Poland", "Germany"], "quotes": {"territories": "Germany and Poland"}}
    assert set(store.draft("Licence", passages, force=True)[0].territories) == {"Germany", "Poland"}
    monkeypatch.setattr(store.engines, "ask", lambda *a, **k: "I can't do that.")
    assert store.draft("Licence", passages, force=True)[1] == "rules"


def read(*clauses, title="Photo licence"):
    return reading.read(title, [{"page": 1, "heading": h, "body": b} for h, b in clauses])


@pytest.mark.parametrize(
    "refused,clauses",
    [
        (
            {"outdoor", "tv"},
            [("2. Use", "The Images may be used on the website. The Images cannot be used on billboards or on television.")],
        ),
        ({"tv", "cinema"}, [("2. Rights granted", "Website use. Television and cinema rights are reserved to the Photographer.")]),
        ({"packaging"}, [("2. Rights granted", "Website and email. Packaging rights remain with the Photographer.")]),
        ({"tv", "cinema"}, [("2. Media", "All media save for television and cinema.")]),
        ({"tv"}, [("2. Media", "All media apart from television.")]),
        ({"tv"}, [("2. Usage", "Website is granted. Should the Client wish to use television, a new licence must be agreed.")]),
        ({"tv", "packaging"}, [("2. Licence", "All media."), ("3. Exceptions", "Television and packaging are excluded.")]),
        (
            {"packaging", "outdoor"},
            [("2. Licence", "All media."), ("9. Special conditions", "Must not appear on packaging or billboards.")],
        ),
        ({"website", "social"}, [("2. Use", "Printed brochures. The Photographer may show the images on her website and social media.")]),
        ({"website"}, [("2. Media", "Online advertising only.")]),
        ({"outdoor"}, [("2. Media", "Website. Outdoor use is subject to payment of 900 GBP.")]),
        ({"tv"}, [("2. Media", "Website. Television on request.")]),
        ({"tv"}, [("2. Usage", "Website and print. The Licensee shall refrain from television use.")]),
        ({"tv"}, [("2. Media", "Website from 1 March 2026 to 28 February 2027; television until 30 June 2026.")]),
        ({"tv", "print"}, [("2. Media", "harbour.jpg: website, print, television. cliff.jpg: website.")]),
        ({"packaging"}, [("2. Usage", "Website. The image is barred from packaging.")]),
        ({"website", "tv"}, [("2. Media", "All media."), ("4. Term", "The licence was terminated on 30 June 2026.")]),
    ],
)
def test_a_refusal_is_never_read_as_permission(refused, clauses):
    r = read(*clauses)
    assert not {c for c in refused if r.channels[c] == "yes"}, r.channels


@pytest.mark.parametrize(
    "text,starts,ends,perpetual",
    [
        (
            "From 1 March 2026 to 28 February 2027, renewable by agreement until 28 February 2029.",
            date(2026, 3, 1),
            date(2027, 2, 28),
            False,
        ),
        ("From March 2026 until February 2027.", date(2026, 3, 1), date(2027, 2, 28), False),
        ("From 1 March 2026 to 28 February 2027. The credit must be kept in perpetuity.", date(2026, 3, 1), date(2027, 2, 28), False),
        ("One year from delivery. The Client may buy a perpetual licence for 4,000 GBP.", None, None, False),
        ("The duty of confidence is perpetual.", None, None, False),
        ("The licence ends on 31 August 2026 and was granted on 1 March 2026.", None, None, False),
        ("The licence is perpetual.", None, None, True),
    ],
)
def test_terms_that_are_easy_to_misread(text, starts, ends, perpetual):
    r = read(("4. Term", text))
    assert (r.starts, r.ends, r.perpetual) == (starts, ends, perpetual)


def test_places():
    assert places.find("Ukraine, Indiana, usage and Germany") == ["Ukraine", "Germany"]
    r = read(("3. Territory", "Worldwide, excluding the United States and Canada."))
    assert (r.territories, r.excluded) == (["Worldwide"], ["United States", "Canada"])
    r = read(("3. Territory", "The image may not be used in the United States. It may be used in Canada."))
    assert (r.territories, r.excluded) == (["Canada"], ["United States"])
    assert read(("3. Territory", "United Kingdom. Use in Ireland requires a further licence.")).territories == ["United Kingdom"]
    yes = [(["Worldwide"], [], "Japan"), (["Europe"], [], "United Kingdom"), (["European Union"], [], "Ireland")]
    no = [
        (["Worldwide"], ["United States"], "United States"),
        (["European Union"], [], "United Kingdom"),
        (["United Kingdom"], [], "Worldwide"),
    ]
    part = [(["Germany"], [], "European Union"), (["Worldwide"], ["France"], "Europe"), (["Worldwide"], ["France"], "Worldwide")]
    for want, cases in (("yes", yes), ("no", no), ("ask", part)):
        assert [places.covers(*x) for x in cases] == [want] * len(cases)
    assert places.exact("UK") == "United Kingdom" and places.exact("Worldwide except the US") is None and places.exact("Ukrain") is None


def test_what_kind_of_contract():
    text = ("Usage", "All media.")
    assert read(text, title="Model consent form").kind == "release"
    assert read(("1", "I am the owner of the cottage and give permission."), text, title="Property release").kind == "release"
    assert read(("2. Usage", "Website. A model release is held by the Licensor.")).kind == "licence"


@pytest.fixture
def bay(world):
    """The bay photo with a confirmed licence for the UK and Ireland, for online use, until a year from now."""
    image = world.add("bay-from-the-ridge.jpg", (FILES / BAY).read_bytes())
    doc = world.add("licence.pdf", (FILES / CONTRACT).read_bytes())
    t = world.sign_in("sea_editor")
    year = date.today().year
    record = body(t, doc, starts=f"{year - 1}-01-01", ends=f"{year + 1}-12-31")
    assert t.put(f"/api/assets/{doc}/licence", json=record).status_code == 200
    return image, doc, t


def test_only_a_fully_understood_question_gets_a_yes(bay):
    t = bay[2]

    def yes(q):
        return ask(t, q)[-1]["text"].startswith("**Yes")

    assert yes("Can we use the bay photo on our website in the UK?") and yes("Can Sea Co use the bay photo in its newsletter?")
    for q in (
        "Can we use the bay photo in Japan?", "Can we use the bay photo on T-shirts?", "Can we use the bay photo?",
        "Can we use the bay photo on the website in the UK and the US?", "Can we use the bay photo on the website until 2050?",
        "Can we use the bay photo on the website on 01/06/2027?", "Can we use the bay photo on the website next summer?",
        "Can we use the bay photo on the website for the next ten years?", "Can we use the bay window photo on the website?",
        "Can we use the bay photo on the website and as a bus wrap?", "When does the bay licence expire?",
        "Can we run the bay photo on the website forever?", "Can we use the bay photo on the website in New York?",
    ):  # fmt: skip
        assert not yes(q), q


def test_new_links_wait_for_a_person(world, bay):
    _, doc, t = bay
    other = world.add("mountain-lake.jpg", (FILES / "skerrow-travel/red-dusk.jpg").read_bytes())  # the name is in the contract
    assert t.get(f"/api/assets/{other}/rights").json()["status"]["state"] == "draft"
    assert t.post(f"/api/assets/{other}/rights/check", json={"channel": "website", "territory": "UK"}).json()["verdict"] == "ask"
    t.post(f"/api/assets/{doc}/licence/images", json={"asset_id": other, "linked": True})
    assert t.get(f"/api/assets/{other}/rights").json()["status"]["state"] == "active"


def test_an_image_left_out_by_name_is_not_linked(world):
    image = world.add("red-dusk.jpg", (FILES / "skerrow-travel/red-dusk.jpg").read_bytes())
    doc = world.add(
        "l.md", b'# Licence\n\n## 1. Term\n\nThe licence is perpetual.\n\n## 2. Use\n\nThis licence does not cover "Red dusk".\n'
    )
    t = world.sign_in("sea_viewer")
    assert t.get(f"/api/assets/{doc}/rights").json()["licence"]
    assert t.get(f"/api/assets/{image}/rights").json()["licences"] == []


def test_an_answer_is_hidden_with_the_contract_it_used(world, bay):
    _, doc, _ = bay
    t = world.sign_in("sea_viewer")
    cv = ask(t, "Can we use the bay photo?")[0]["conversation_id"]
    assert "not included" in t.get(f"/api/conversations/{cv}").text  # a condition of the contract
    world.sign_in("admin").post(f"/api/assets/{doc}/move", json={"client_id": str(world.tea)})
    after = t.get(f"/api/conversations/{cv}")
    assert "not included" not in after.text and after.json()["messages"][1]["hidden"]


def test_an_outdated_page_cannot_undo_a_correction(world, bay):
    _, doc, t = bay
    stale = body(t, doc)
    fixed = body(t, doc)
    fixed["channels"] = fixed["channels"] | {"website": "no"}
    assert world.sign_in("admin").put(f"/api/assets/{doc}/licence", json=fixed).status_code == 200
    assert t.put(f"/api/assets/{doc}/licence", json=stale).status_code == 409
    assert t.get(f"/api/assets/{doc}/rights").json()["licence"]["channels"]["website"] == "no"


def test_typed_places_are_never_guessed(bay):
    image, doc, t = bay
    for bad in ("Worldwide except United States", "Ukrain"):
        assert t.put(f"/api/assets/{doc}/licence", json=body(t, doc, territories=[bad])).status_code == 422
        assert t.post(f"/api/assets/{image}/rights/check", json={"channel": "website", "territory": bad}).status_code == 422
    assert t.post(f"/api/assets/{image}/rights/check", json={"channel": "website", "territory": "UK, USA"}).json()["verdict"] != "yes"


def use(text):
    return read(("2. Permitted use", text)).channels


@pytest.mark.parametrize(
    "refused, text",
    [
        ("tv", "Website. Television is out of scope."),
        ("tv radio", "Website. Television: n/a. Radio: nil."),
        ("tv", "Website use is covered; for television contact the studio."),
        ("print tv", "Website. Rates for print and television are listed in Schedule B."),
        ("tv", "Website. TV rights can be purchased."),
        ("print", "The image is licensed for web. Print is sold separately."),
        ("cinema", "Website. Use in cinema would breach this licence."),
        ("tv", "The Client may use the image on its website in place of the television still."),
        ("tv cinema", "All media (excl. TV and cinema)."),
        ("tv", "All media bar television."),
        ("outdoor", "All media less outdoor."),
        ("packaging", "All media, minus packaging."),
        ("tv", "All media but television."),
        ("website print", "The Client may use the image in all media within the travel sector."),
        ("social", "The image may be used on the website for the full term and on social media for the first three months."),
        ("social", "The image may be used on social media until the end of June 2026."),
    ],
)
def test_a_mentioned_use_is_not_a_granted_one(refused, text):
    got = use(text)
    assert not [c for c in refused.split() if got[c] == "yes"], got


@pytest.mark.parametrize(
    "allowed, text",
    [
        ("website print", "The Client may use the Images on its website and in print, subject to the terms of this agreement."),
        ("website social", "The Client may use the images on its website and social media for no additional fee."),
        ("website tv packaging", "All media, without restriction."),
        ("website", "The Client may not resell the image but may use it on its website."),
        ("website email", "The licensee is entitled to use the picture on its website and in email newsletters."),
        ("website", "The Client may use the images on its website provided that the photographer is credited."),
        ("website print", "On payment of the fee, the Client may use the images on its website and in print."),
        ("website social print", "Licensed Media: Website, Social Media, Print"),
    ],
)
def test_usual_phrases_do_not_block_a_grant(allowed, text):
    got = use(text)
    assert all(got[c] == "yes" for c in allowed.split()), got


@pytest.mark.parametrize(
    "limit", ["for non-commercial purposes only", "in a single post", "up to 5,000 copies", "on its password-protected intranet website"]
)
def test_limits_on_a_granted_use_are_shown(limit):
    assert limit in read(("2. Permitted use", f"The Client may use the image on its website {limit}.")).restrictions


@pytest.mark.parametrize(
    "text, wanted, result",
    [
        ("Worldwide, excluding the Middle East.", "Saudi Arabia", "no"),
        ("Worldwide except South America.", "Brazil", "no"),
        ("Worldwide excluding Scandinavia.", "Norway", "no"),
        ("The United Kingdom excluding Scotland.", "Scotland", "no"),
        ("The United Kingdom excluding Scotland.", "England", "yes"),
        ("The United Kingdom excluding Scotland.", "United Kingdom", "ask"),
        ("All of Europe with the exclusion of Germany.", "Germany", "no"),
        ("England and Wales.", "United Kingdom", "ask"),
        ("South Africa.", "Kenya", "no"),
        ("South Africa.", "South Africa", "yes"),
    ],
)
def test_regions_and_parts_of_countries(text, wanted, result):
    r = read(("3. Territory", text))
    assert places.covers(r.territories, r.excluded, wanted) == result, (r.territories, r.excluded)


@pytest.mark.parametrize(
    "text",
    ["Eastern Europe.", "Continental Europe.", "Southeast Asia.", "United States excluding California.", "Greater London, United Kingdom."],
)
def test_a_place_that_is_not_known_leaves_the_territory_open(text):
    r = read(("3. Territory", text))
    assert not r.territories and "set by hand" in r.restrictions


def test_where_the_client_is_registered_is_not_the_territory():
    r = read(
        ("2. Permitted use", "The Licensee, a company registered in France, may use the image on its website."),
        ("3. Territory", "United Kingdom."),
    )
    assert r.territories == ["United Kingdom"]


def test_two_end_dates_are_not_one_term():
    r = read(("4. Term", "The licence runs until 30 June 2026 for the website and until 31 December 2027 for social media."))
    assert r.starts is None and r.ends is None
    assert not read(("4. Term", "The licence is non-perpetual.")).perpetual


def test_agreements_with_people_and_owners_are_releases():
    for title, text in (
        ("Talent agreement", "I, Anna Bell, allow the studio to use my likeness on its website."),
        ("Appearance agreement", "The Talent permits the Producer to use the likeness in all media."),
        ("Location agreement", "The Owner permits the Agency to use pictures of the house on the website."),
        ("Photo release Anna", "Anna Bell releases the pictures for use in all media."),
        ("Agreement", "This agreement is between two parties."),
    ):
        assert read(("2. Permitted use", text), title=title).kind == "release", title


def test_open_dates_small_words_and_ads_in_questions():
    today = date(2026, 12, 24)

    def left(q):
        return question.unclear(question.use(q, today), {"bay"})

    for q in ("from January", "from January 2027 on", "starting in February", "from 1 January 2027", "in NZ", "in LA"):
        assert left(f"Can we use the bay photo on the website {q}?"), q
    for q in ("from 1 January 2027 to 1 March 2027", "from January to March", "right now", "from now on"):
        assert not left(f"Can we use the bay photo on our new website {q}?"), q
    assert question.use("Can we run the bay photo as an Instagram ad?", today).channels == ["online_ads", "social"]
    assert question.use("Can we use the bay photo on our homepage?", today).channels == ["website"]


def test_moving_a_contract_proposes_links_in_its_new_client(world, pair):
    image, doc = pair
    admin = world.sign_in("admin")
    for client in (world.tea, world.sea):
        for x in (image, doc):
            assert admin.post(f"/api/assets/{x}/move", json={"client_id": str(client)}).status_code == 200
        with db.conn() as c:
            links = c.execute("SELECT approved FROM licence_assets WHERE document_id = %s AND asset_id = %s", (doc, image)).fetchall()
        assert [x["approved"] for x in links] == [False]
