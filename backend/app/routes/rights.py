from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, StringConstraints, model_validator

from ..access import get_asset, visible
from ..auth import User, current_user
from ..db import conn
from ..rights import check, places, store
from ..rights.reading import CHANNELS

router = APIRouter(tags=["rights"])
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
FIELDS = """document_id kind licensor starts ends perpetual exclusive credit channels territories excluded restrictions evidence engine
dismissed confirmed_at updated_at""".split()
SHOWN = ", ".join(f"l.{f}" for f in FIELDS)


def _public(lic: dict) -> dict:
    return {k: v for k, v in lic.items() if k in (*FIELDS, "title", "approved")} | {"confirmed": bool(lic["confirmed_at"])}


@router.get("/channels")
def channels(_: User = Depends(current_user)):
    return CHANNELS


@router.get("/assets/{asset_id}/rights")
def asset_rights(asset_id: UUID, user: User = Depends(current_user)):
    """For an image: its mark and the contracts behind it. For a document: what was read from it and its images."""
    with conn() as c:
        a = get_asset(c, user, asset_id)
        if a["kind"] in ("image", "video"):
            licences, hidden = store.for_images(c, user, [asset_id])[asset_id]
            return {"status": check.status(licences, hidden), "licences": [_public(x) for x in licences], "hidden": hidden}
        lic = c.execute(
            f"SELECT {SHOWN}, u.name AS confirmed_by FROM licences l LEFT JOIN users u ON u.id = l.confirmed_by WHERE document_id = %s",
            (asset_id,),
        ).fetchone()
        see, p = visible(user)
        images = c.execute(
            f"SELECT a.id, a.title, coalesce(la.linked, false) AS linked, coalesce(la.approved, false) AS approved FROM assets a"
            f" LEFT JOIN licence_assets la ON la.asset_id = a.id AND la.document_id = %(doc)s"
            f" WHERE a.kind IN ('image', 'video')"
            f" AND a.client_id = %(cl)s AND {see} ORDER BY a.title",
            {"doc": asset_id, "cl": a["client_id"], **p},
        ).fetchall()
    return {
        "licence": lic and {**_public(lic), "confirmed_by": lic["confirmed_by"]},
        "images": [i for i in images if i["linked"]],
        "others": [i for i in images if not i["linked"]] if a["can_edit"] else [],
    }


class Plan(BaseModel):
    channel: Literal[tuple(CHANNELS)] | None = None  # type: ignore[valid-type]
    territory: Short | None = None  # one place, or several with commas between them
    start: date | None = None
    end: date | None = None

    @model_validator(mode="after")
    def order(self):
        self.start = self.start or date.today()
        self.end = self.end or self.start
        if self.end < self.start:
            raise ValueError("The last day is before the first day")
        return self


@router.post("/assets/{asset_id}/rights/check")
def check_use(asset_id: UUID, body: Plan, user: User = Depends(current_user)):
    where = _places(body.territory.split(",")) if body.territory else []
    with conn() as c:
        a = get_asset(c, user, asset_id)
        if a["kind"] not in ("image", "video"):
            raise HTTPException(422, "Only images and videos can be checked.")
        licences, hidden = store.for_images(c, user, [asset_id])[asset_id]
    return check.check(licences, hidden, body.channel, where, body.start, body.end)


def _places(names: list[str]) -> list[str]:
    """Known names only: a place that isn't understood must not turn into another one."""
    out = []
    for name in filter(None, (n.strip() for n in names)):
        if not (known := places.exact(name)):
            raise HTTPException(422, f"“{name}” isn't a country or region we know. Use one name each, with commas between them.")
        out.append(known)
    return list(dict.fromkeys(out))


class Licence(BaseModel):
    kind: Literal["licence", "release"]
    licensor: Short | None = None
    starts: date | None = None
    ends: date | None = None
    perpetual: bool = False
    exclusive: bool | None = None
    credit: Short | None = None
    channels: dict[Literal[tuple(CHANNELS)], Literal["yes", "no", "ask"]]  # type: ignore[valid-type]
    territories: list[Short] = Field(max_length=200)
    excluded: list[Short] = Field([], max_length=200)
    images: list[UUID] = Field([], max_length=2000)  # the linked images this person looked at and approves
    updated_at: datetime  # of the record they looked at
    restrictions: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] = ""

    @model_validator(mode="after")
    def order(self):
        if self.starts and self.ends and self.ends < self.starts:
            raise ValueError("The end date is before the start date")
        if self.perpetual and self.ends:
            raise ValueError("A contract with an end date isn't perpetual")
        return self


def _contract(c, user: User, document_id: UUID) -> dict:
    a = get_asset(c, user, document_id, "editor")
    if a["kind"] != "document":
        raise HTTPException(422, "Only documents can be contracts.")
    if a["status"] != "ready":
        raise HTTPException(409, "This contract has to be read first. Try again when it's ready.")
    return a


@router.put("/assets/{document_id}/licence")
def confirm(document_id: UUID, body: Licence, user: User = Depends(current_user)):
    """Saves what a person checked. From here on, the record counts."""
    with conn() as c:
        _contract(c, user, document_id)
        old = c.execute("SELECT * FROM licences WHERE document_id = %s FOR UPDATE", (document_id,)).fetchone()
        if not old:
            raise HTTPException(404, "This document has no rights record. Read it as a contract first.")
        if old["updated_at"] != body.updated_at:
            raise HTTPException(409, "Someone else changed this record while you had it open. Load the page again to see it.")
        unread = c.execute(
            "SELECT a.title FROM licence_assets la JOIN assets a ON a.id = la.asset_id"
            " WHERE la.document_id = %s AND la.linked AND a.id = ANY(%s) AND a.status <> 'ready' LIMIT 1",
            (document_id, body.images),
        ).fetchone()
        if unread:  # nobody has seen its new version yet
            raise HTTPException(409, f"{unread['title']} is still being read. Load the page again in a moment.")
        new = body.model_dump(exclude={"images", "updated_at"})
        new["territories"], new["excluded"] = _places(new["territories"]), _places(new["excluded"])
        new["channels"] = {k: new["channels"].get(k, "ask") for k in CHANNELS}
        # A clause proves the value it was read from. When a person changes the value, the quote no longer backs it.
        proof = dict(old["evidence"])
        if (old["starts"], old["ends"], old["perpetual"]) != (new["starts"], new["ends"], new["perpetual"]):
            proof.pop("term", None)
        for k in ("territories", "excluded", "credit", "exclusive"):
            if old[k] != new[k]:
                proof.pop(k, None)
        for k in CHANNELS:
            if old["channels"].get(k) != new["channels"][k]:
                proof[f"channel:{k}"] = {}
        c.execute(
            "UPDATE licences SET kind = %(kind)s, licensor = %(licensor)s, starts = %(starts)s, ends = %(ends)s, perpetual = %(perpetual)s,"
            " exclusive = %(exclusive)s, credit = %(credit)s, channels = %(channels)s, territories = %(territories)s,"
            " excluded = %(excluded)s,"
            " restrictions = %(restrictions)s, evidence = %(evidence)s, dismissed = false, confirmed_by = %(by)s, confirmed_at = now(),"
            " updated_at = now() WHERE document_id = %(id)s",
            new | {"channels": Jsonb(new["channels"]), "evidence": Jsonb(proof), "by": user.id, "id": document_id},
        )
        c.execute(
            "UPDATE licence_assets SET approved = true WHERE document_id = %s AND linked AND asset_id = ANY(%s)", (document_id, body.images)
        )
    return {"ok": True}


@router.post("/assets/{document_id}/licence/read")
def read_again(document_id: UUID, user: User = Depends(current_user)):
    """Reads the document as a contract, also when it didn't look like one. Replaces the current record with a draft."""
    with conn() as c:
        a = _contract(c, user, document_id)
        passages = c.execute(
            "SELECT page, heading, body FROM chunks WHERE asset_id = %s AND source = 'document' ORDER BY ord", (document_id,)
        ).fetchall()
    found = store.draft(a["title"], passages, force=True)
    if not found:
        raise HTTPException(422, "This document has no readable text.")
    with conn() as c:
        _contract(c, user, document_id)
        store.save_draft(c, document_id, found, force=True)
        store.link(c, a["client_id"])
    return {"ok": True}


@router.delete("/assets/{document_id}/licence")
def dismiss(document_id: UUID, user: User = Depends(current_user)):
    """Marks a document as not being a contract."""
    with conn() as c:
        _contract(c, user, document_id)
        c.execute(
            "UPDATE licences SET dismissed = true, confirmed_at = NULL, confirmed_by = NULL, updated_at = now() WHERE document_id = %s",
            (document_id,),
        )
    return {"ok": True}


class Link(BaseModel):
    asset_id: UUID
    linked: bool


@router.post("/assets/{document_id}/licence/images")
def set_link(document_id: UUID, body: Link, user: User = Depends(current_user)):
    with conn() as c:
        doc = _contract(c, user, document_id)
        image = get_asset(c, user, body.asset_id, "editor")
        if image["status"] != "ready":
            raise HTTPException(409, f"{image['title']} is still being read. Try again in a moment.")
        if image["kind"] not in ("image", "video") or image["client_id"] != doc["client_id"]:
            raise HTTPException(422, "Choose an image of the same client.")
        if not c.execute("SELECT 1 FROM licences WHERE document_id = %s AND NOT dismissed", (document_id,)).fetchone():
            raise HTTPException(404, "This document has no rights record.")
        c.execute(
            "INSERT INTO licence_assets (document_id, asset_id, linked, automatic, approved) VALUES (%s, %s, %s, false, true)"
            " ON CONFLICT (document_id, asset_id) DO UPDATE SET linked = excluded.linked, automatic = false, approved = true",
            (document_id, body.asset_id, body.linked),
        )
    return {"ok": True}


@router.get("/rights")
def overview(client_id: UUID | None = None, user: User = Depends(current_user)):
    """Every image by its rights mark, the most urgent first, and the contracts waiting for a person."""
    see, p = visible(user)
    p["cl"] = client_id
    with conn() as c:
        images = c.execute(
            f"SELECT a.id, a.title, a.width, a.height, cl.name AS client FROM assets a JOIN clients cl ON cl.id = a.client_id"
            f" WHERE a.kind IN ('image', 'video')"
            f" AND a.status = 'ready' AND {see} AND (%(cl)s::uuid IS NULL OR a.client_id = %(cl)s) ORDER BY a.title",
            p,
        ).fetchall()
        known = store.for_images(c, user, [i["id"] for i in images])
        drafts = c.execute(
            f"SELECT a.id, a.title, cl.name AS client, l.kind, l.licensor, l.starts, l.ends, l.perpetual FROM licences l"
            f" JOIN assets a ON a.id = l.document_id JOIN clients cl ON cl.id = a.client_id"
            f" WHERE l.confirmed_at IS NULL AND NOT l.dismissed"
            f" AND {see} AND (%(cl)s::uuid IS NULL OR a.client_id = %(cl)s) ORDER BY a.title",
            p,
        ).fetchall()
    for i in images:
        i["rights"] = check.status(*known[i["id"]])
        i["contracts"] = [{"id": x["document_id"], "title": x["title"]} for x in known[i["id"]][0]]
    images.sort(key=lambda i: (i["rights"]["until"] or date.max, i["title"]))
    return {"images": images, "drafts": drafts}
