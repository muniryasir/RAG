from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field

from .. import search, storage
from ..access import check_place, get_asset, visible
from ..auth import User, current_user
from ..config import settings
from ..db import conn
from ..files import send_original, send_preview
from ..ingest import cards, extract, index, worker
from ..rights import check, store

router = APIRouter(tags=["library"])
LIST = (
    "a.id, a.title, a.filename, a.kind, a.mime, a.size, a.width, a.height, a.pages, a.duration, a.version, a.ocr_pages,"
    " a.tags, a.status, a.error,"
    " a.client_id, a.project_id, a.created_at, a.updated_at, cl.name AS client, pr.name AS project"
)
JOINS = "FROM assets a JOIN clients cl ON cl.id = a.client_id LEFT JOIN projects pr ON pr.id = a.project_id"


@router.get("/places")
def places(user: User = Depends(current_user)):
    """Clients and projects this person can open, with file counts and where they may add files."""
    see, p = visible(user)
    with conn() as c:
        if user.is_admin:
            grants = None
            clients = c.execute("SELECT id, name FROM clients ORDER BY name").fetchall()
        else:
            grants = c.execute("SELECT client_id, project_id, role FROM grants WHERE user_id = %s", (user.id,)).fetchall()
            clients = c.execute(
                "SELECT id, name FROM clients WHERE id = ANY(%s) ORDER BY name",
                ([g["client_id"] for g in grants],),
            ).fetchall()
        projects = c.execute("SELECT id, client_id, name FROM projects ORDER BY name").fetchall()
        counts = c.execute(f"SELECT a.client_id, a.project_id, count(*) AS n FROM assets a WHERE {see} GROUP BY 1, 2", p).fetchall()

    def role(client_id, project_id):
        if grants is None:
            return "editor"
        found = {g["role"] for g in grants if g["client_id"] == client_id and g["project_id"] in (None, project_id)}
        return "editor" if "editor" in found else "viewer" if found else None

    out = []
    for cl in clients:
        inside = [
            {
                "id": pr["id"],
                "name": pr["name"],
                "role": r,
                "files": sum(n["n"] for n in counts if n["project_id"] == pr["id"]),
            }
            for pr in projects
            if pr["client_id"] == cl["id"] and (r := role(cl["id"], pr["id"]))
        ]
        files = sum(n["n"] for n in counts if n["client_id"] == cl["id"])
        out.append({**cl, "role": role(cl["id"], None), "files": files, "projects": inside})
    return out


@router.get("/assets")
def list_assets(
    user: User = Depends(current_user),
    q: Annotated[str, Query(max_length=300)] = "",
    client_id: UUID | None = None,
    project_id: UUID | None = None,
    kind: Annotated[str | None, Query(pattern="^(image|document|video|audio)$")] = None,
    tag: Annotated[str | None, Query(max_length=40)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 60,
):
    filters = search.Filters(client_id, project_id, kind)
    see, p = visible(user)
    with conn() as c:
        if q.strip():
            ranked = search.library(c, user, q.strip(), filters)
            rows = c.execute(
                f"SELECT {LIST} {JOINS} WHERE a.id = ANY(%(ids)s) AND {see}",
                {"ids": [r["id"] for r in ranked], **p},
            ).fetchall()
            by_id = {r["id"]: r for r in rows}
            items = [{**by_id[r["id"]], "match": r["match"], "looks_like": r["looks_like"]} for r in ranked if r["id"] in by_id]
            if tag:
                items = [i for i in items if tag in i["tags"]]
            return {"items": _mark(c, user, items[offset : offset + limit]), "total": len(items)}
        more, extra = filters.sql()
        if tag:
            more += " AND %(tag)s = ANY(a.tags)"
        p |= extra | {"tag": tag, "limit": limit, "offset": offset}
        total = c.execute(f"SELECT count(*) AS n {JOINS} WHERE {see}{more}", p).fetchone()["n"]
        items = c.execute(
            f"SELECT {LIST} {JOINS} WHERE {see}{more} ORDER BY a.created_at DESC, a.id LIMIT %(limit)s OFFSET %(offset)s",
            p,
        ).fetchall()
        return {"items": _mark(c, user, items), "total": total}


def _mark(c, user: User, items: list[dict]) -> list[dict]:
    """Adds the rights mark to each image."""
    known = store.for_images(c, user, [i["id"] for i in items if i["kind"] in ("image", "video")])
    for i in items:
        i["rights"] = check.status(*known[i["id"]]) if i["id"] in known else None
    return items


@router.post("/assets", status_code=201)
def upload(
    file: Annotated[UploadFile, File()],
    client_id: Annotated[UUID, Form()],
    project_id: Annotated[UUID | None, Form()] = None,
    user: User = Depends(current_user),
):
    with conn() as c:
        check_place(c, user, client_id, project_id)
    new = _take(file)
    stem = new["filename"].rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()
    title = (stem[:1].upper() + stem[1:]) or new["filename"]
    see, p = visible(user)
    try:
        with conn() as c:
            same = c.execute(
                f"SELECT a.id, a.title FROM assets a WHERE a.sha256 = %(sha)s AND {see} LIMIT 5", {"sha": new["sha256"], **p}
            ).fetchall()
            row = c.execute(
                "INSERT INTO assets (client_id, project_id, kind, title, filename, mime, size, sha256, storage_key, uploaded_by) VALUES"
                " (%(cl)s, %(pr)s, %(kind)s, %(title)s, %(filename)s, %(mime)s, %(size)s, %(sha256)s, %(storage_key)s, %(by)s)"
                " RETURNING id",
                new | {"cl": client_id, "pr": project_id, "title": title, "by": user.id},
            ).fetchone()
    except BaseException:
        storage.delete(new["storage_key"])
        raise
    worker.wake()
    return {"id": row["id"], "status": "queued", "same_as": same}


@router.get("/assets/{asset_id}")
def asset(asset_id: UUID, user: User = Depends(current_user)):
    with conn() as c:
        a = get_asset(c, user, asset_id)
        a["passages"] = c.execute(
            "SELECT id, page, heading, body, at_seconds FROM chunks WHERE asset_id = %s AND source = 'document' ORDER BY ord LIMIT 500",
            (asset_id,),
        ).fetchall()
        by = c.execute("SELECT name FROM users WHERE id = %s", (a["uploaded_by"],)).fetchone()
        a["versions"] = (
            a["can_edit"]
            and c.execute(
                "SELECT v.version, v.filename, v.size, v.replaced_at, u.name AS uploaded_by,"
                " (SELECT count(*) FROM share_assets sa JOIN shares s ON s.id = sa.share_id WHERE sa.asset_id = v.asset_id"
                "  AND sa.version = v.version AND s.expires_at > now()) AS links FROM asset_versions v"
                " LEFT JOIN users u ON u.id = v.uploaded_by WHERE v.asset_id = %s ORDER BY v.version DESC",
                (asset_id,),
            ).fetchall()
            or []
        )
        see, p = visible(user)
        a["alike"] = c.execute(
            f"SELECT a.id, a.title, cl.name AS client, a.sha256 = %(sha)s AS same FROM assets a JOIN clients cl ON cl.id = a.client_id"
            f" WHERE a.id <> %(id)s AND {see} AND (a.sha256 = %(sha)s OR bit_count(a.looks # %(looks)s::bit(64)) <= 6)"
            f" ORDER BY same DESC, a.title LIMIT 12",
            {"id": asset_id, "sha": a["sha256"], "looks": a["looks"], **p},
        ).fetchall()
    a["uploaded_by"] = by and by["name"]
    for private in ("storage_key", "sha256", "claimed_at", "attempts", "looks"):
        a.pop(private)
    return a


class CardEdit(BaseModel):
    card: str = Field(max_length=60_000)


@router.put("/assets/{asset_id}/card")
def edit_card(asset_id: UUID, body: CardEdit, user: User = Depends(current_user)):
    with conn() as c:
        a = get_asset(c, user, asset_id, "editor")
    if a["status"] not in ("ready", "failed"):
        raise HTTPException(409, "This file is still being processed. Try again in a moment.")
    try:
        card, title, tags = cards.edited(a, body.card)
    except cards.BadCard as e:
        raise HTTPException(422, str(e)) from e
    chunks = index.card_chunks(card)
    vectors = index.embed(chunks, title)
    with conn() as c:
        saved = c.execute(
            "UPDATE assets SET card_md = %s, title = %s, tags = %s, card_edited = true, card_version = version, updated_at = now()"
            " WHERE id = %s AND status IN ('ready', 'failed') RETURNING id",
            (card, title, tags, asset_id),
        ).fetchone()
        if not saved:  # someone started a new reading in the meantime
            raise HTTPException(409, "This file is being processed again. Try again in a moment.")
        index.store(c, asset_id, "card", chunks, vectors)
        store.link(c, a["client_id"])  # a contract may name the new title
    return {"card_md": card, "title": title, "tags": tags}


class Move(BaseModel):
    client_id: UUID
    project_id: UUID | None = None


@router.post("/assets/{asset_id}/move")
def move(asset_id: UUID, body: Move, user: User = Depends(current_user)):
    with conn() as c:
        a = get_asset(c, user, asset_id, "editor")
        if a["status"] not in ("ready", "failed"):
            raise HTTPException(409, "This file is still being processed. Try again in a moment.")
        check_place(c, user, body.client_id, body.project_id)
        c.execute(
            "UPDATE assets SET client_id = %s, project_id = %s WHERE id = %s",
            (body.client_id, body.project_id, asset_id),
        )
        if body.client_id != a["client_id"]:
            c.execute("DELETE FROM licence_assets WHERE %s IN (document_id, asset_id)", (asset_id,))
            store.link(c, body.client_id)
        if a["card_md"]:
            fresh = get_asset(c, user, asset_id)
            c.execute(
                "UPDATE assets SET card_md = %s, updated_at = now() WHERE id = %s",
                (cards.edited(fresh, a["card_md"])[0], asset_id),
            )
    return {"ok": True}


@router.post("/assets/{asset_id}/reprocess")
def reprocess(asset_id: UUID, user: User = Depends(current_user)):
    with conn() as c:
        get_asset(c, user, asset_id, "editor")
        c.execute(
            "UPDATE assets SET status = 'queued', attempts = 0, error = NULL WHERE id = %s AND status IN ('ready', 'failed')",
            (asset_id,),
        )
    worker.wake()
    return {"ok": True}


@router.delete("/assets/{asset_id}")
def delete(asset_id: UUID, user: User = Depends(current_user)):
    with conn() as c:
        a = get_asset(c, user, asset_id, "editor")
        keys = [v["storage_key"] for v in c.execute("SELECT storage_key FROM asset_versions WHERE asset_id = %s", (asset_id,))]
        c.execute("DELETE FROM assets WHERE id = %s", (asset_id,))
    for key in [a["storage_key"], *keys]:
        storage.delete(key)
    return {"ok": True}


@router.get("/assets/{asset_id}/file")
def download(request: Request, asset_id: UUID, inline: bool = False, user: User = Depends(current_user)):
    with conn() as c:
        a = get_asset(c, user, asset_id)
    return send_original(request, a, inline)


@router.get("/assets/{asset_id}/preview")
def preview(
    request: Request,
    asset_id: UUID,
    size: Annotated[str, Query(pattern="^(thumb|large)$")] = "thumb",
    page: Annotated[int, Query(ge=1, le=settings.max_pages)] = 1,
    user: User = Depends(current_user),
):
    with conn() as c:
        a = get_asset(c, user, asset_id)
    return send_preview(request, a, size, page)


# Versions


def _take(file: UploadFile) -> dict:
    """Stores an upload and works out what it is. The caller deletes it again if anything later fails."""
    filename = (file.filename or "file").replace("\\", "/").split("/")[-1].strip()[:200] or "file"
    filename = "".join(ch for ch in filename if ch.isprintable())
    key, size, sha = storage.save(file.file)
    try:
        kind, mime = extract.sniff(storage.original(key), filename)
    except extract.Unreadable as e:
        storage.delete(key)
        raise HTTPException(422, str(e)) from e
    except BaseException:
        storage.delete(key)
        raise
    return {"kind": kind, "mime": mime, "filename": filename, "storage_key": key, "size": size, "sha256": sha}


def _replace(c, a: dict, new: dict, user: User) -> None:
    """Puts a new file in an asset's place and keeps the old one. Its card, links and rights records stay with it."""
    if new["kind"] != a["kind"]:
        raise HTTPException(422, f"A new version of this {a['kind']} has to be {'an' if a['kind'][0] in 'ai' else 'a'} {a['kind']} too.")
    if new["sha256"] == a["sha256"]:
        raise HTTPException(409, "That is the same file as the current version.")
    ok = c.execute(
        "UPDATE assets SET filename = %(filename)s, mime = %(mime)s, size = %(size)s, sha256 = %(sha256)s, storage_key = %(storage_key)s,"
        " version = version + 1, uploaded_by = %(by)s, status = 'queued', attempts = 0, error = NULL, looks = NULL, updated_at = now()"
        " WHERE id = %(id)s AND version = %(v)s AND status IN ('ready', 'failed') RETURNING id",
        new | {"id": a["id"], "v": a["version"], "by": user.id},
    ).fetchone()
    if not ok:
        raise HTTPException(409, "This file is being processed or was just changed. Try again in a moment.")
    old = {
        k: a[k]
        for k in ("filename", "mime", "size", "sha256", "storage_key", "uploaded_by", "version", "width", "height", "pages", "duration")
    }
    c.execute(
        "INSERT INTO asset_versions (asset_id, version, filename, mime, size, sha256, storage_key, uploaded_by,"
        " width, height, pages, duration)"
        " VALUES (%(id)s, %(version)s, %(filename)s, %(mime)s, %(size)s, %(sha256)s, %(storage_key)s, %(uploaded_by)s,"
        " %(width)s, %(height)s, %(pages)s, %(duration)s)",
        old | {"id": a["id"]},
    )
    # Nothing may be found by, or answered from, what the old file said or showed.
    c.execute("DELETE FROM chunks WHERE asset_id = %s AND (source = 'document' OR NOT %s)", (a["id"], a["card_edited"]))
    c.execute("DELETE FROM image_vectors WHERE asset_id = %s", (a["id"],))
    if not a["card_edited"]:
        c.execute("UPDATE assets SET card_md = '', tags = '{}' WHERE id = %s", (a["id"],))
    # What someone confirmed was the old file. A new contract, or a new picture under an old contract, needs a new look.
    # The new time also turns away a form that was opened before.
    c.execute(
        "UPDATE licences SET confirmed_at = NULL, confirmed_by = NULL, dismissed = false, updated_at = now() WHERE document_id = %s",
        (a["id"],),
    )
    c.execute(
        "UPDATE licences SET updated_at = now() WHERE document_id IN (SELECT document_id FROM licence_assets WHERE asset_id = %s)",
        (a["id"],),
    )
    c.execute("UPDATE licence_assets SET approved = false WHERE %s IN (document_id, asset_id)", (a["id"],))


@router.post("/assets/{asset_id}/versions", status_code=201)
def add_version(asset_id: UUID, file: Annotated[UploadFile, File()], user: User = Depends(current_user)):
    with conn() as c:
        get_asset(c, user, asset_id, "editor")
    new = _take(file)
    try:
        with conn() as c:
            _replace(c, get_asset(c, user, asset_id, "editor"), new, user)
    except BaseException:
        storage.delete(new["storage_key"])
        raise
    worker.wake()
    return {"ok": True}


def _version(c, asset_id: UUID, version: int) -> dict:
    v = c.execute("SELECT * FROM asset_versions WHERE asset_id = %s AND version = %s", (asset_id, version)).fetchone()
    if not v:
        raise HTTPException(404, "That version doesn't exist.")
    return v


@router.get("/assets/{asset_id}/versions/{version}/file")
def download_version(request: Request, asset_id: UUID, version: int, user: User = Depends(current_user)):
    with conn() as c:
        get_asset(c, user, asset_id, "editor")
        old = _version(c, asset_id, version)
    return send_original(request, old)


@router.delete("/assets/{asset_id}/versions/{version}")
def delete_version(asset_id: UUID, version: int, user: User = Depends(current_user)):
    with conn() as c:
        get_asset(c, user, asset_id, "editor")
        key = _version(c, asset_id, version)["storage_key"]
        c.execute("DELETE FROM asset_versions WHERE asset_id = %s AND version = %s", (asset_id, version))
    storage.delete(key)
    return {"ok": True}


@router.post("/assets/{asset_id}/versions/{version}/restore", status_code=201)
def restore(asset_id: UUID, version: int, user: User = Depends(current_user)):
    """Brings an earlier file back as the newest version, so nothing in between is lost."""
    with conn() as c:
        a = get_asset(c, user, asset_id, "editor")
        old = _version(c, asset_id, version)
        key = storage.copy(old["storage_key"])
        try:
            _replace(c, a, {k: old[k] for k in ("filename", "mime", "size", "sha256")} | {"kind": a["kind"], "storage_key": key}, user)
        except BaseException:
            storage.delete(key)
            raise
    worker.wake()
    return {"ok": True}
