from typing import Annotated
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import search, storage
from ..access import check_place, get_asset, visible
from ..auth import User, current_user
from ..config import settings
from ..db import conn
from ..ingest import cards, extract, index, worker
from ..rights import check, store

router = APIRouter(tags=["library"])
LIST = (
    "a.id, a.title, a.filename, a.kind, a.mime, a.size, a.width, a.height, a.pages, a.ocr_pages, a.tags, a.status, a.error,"
    " a.client_id, a.project_id, a.created_at, a.updated_at, cl.name AS client, pr.name AS project"
)
JOINS = "FROM assets a JOIN clients cl ON cl.id = a.client_id LEFT JOIN projects pr ON pr.id = a.project_id"
PRIVATE = {"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"}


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
    kind: Annotated[str | None, Query(pattern="^(image|document)$")] = None,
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
    known = store.for_images(c, user, [i["id"] for i in items if i["kind"] == "image"])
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
    filename = (file.filename or "file").replace("\\", "/").split("/")[-1].strip()[:200] or "file"
    filename = "".join(ch for ch in filename if ch.isprintable())
    key, size, sha = storage.save(file.file)
    try:
        kind, mime = extract.sniff(storage.original(key), filename)
        stem = filename.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()
        title = (stem[:1].upper() + stem[1:]) or filename
        with conn() as c:
            row = c.execute(
                "INSERT INTO assets (client_id, project_id, kind, title, filename, mime, size, sha256, storage_key, uploaded_by)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                (client_id, project_id, kind, title, filename, mime, size, sha, key, user.id),
            ).fetchone()
    except extract.Unreadable as e:
        storage.delete(key)
        raise HTTPException(422, str(e)) from e
    except BaseException:
        storage.delete(key)
        raise
    worker.wake()
    return {"id": row["id"], "status": "queued"}


@router.get("/assets/{asset_id}")
def asset(asset_id: UUID, user: User = Depends(current_user)):
    with conn() as c:
        a = get_asset(c, user, asset_id)
        a["passages"] = c.execute(
            "SELECT id, page, heading, body FROM chunks WHERE asset_id = %s AND source = 'document' ORDER BY ord LIMIT 500",
            (asset_id,),
        ).fetchall()
        by = c.execute("SELECT name FROM users WHERE id = %s", (a["uploaded_by"],)).fetchone()
    a["uploaded_by"] = by and by["name"]
    for private in ("storage_key", "sha256", "claimed_at", "attempts"):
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
            "UPDATE assets SET card_md = %s, title = %s, tags = %s, card_edited = true, updated_at = now()"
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
        c.execute("DELETE FROM assets WHERE id = %s", (asset_id,))
    storage.delete(a["storage_key"])
    return {"ok": True}


@router.get("/assets/{asset_id}/file")
def download(asset_id: UUID, inline: bool = False, user: User = Depends(current_user)):
    with conn() as c:
        a = get_asset(c, user, asset_id)
    show = inline and (a["mime"] == "application/pdf" or a["mime"].startswith("image/"))
    headers = PRIVATE | {"Content-Disposition": f"{'inline' if show else 'attachment'}; filename*=UTF-8''{quote(a['filename'], safe='')}"}
    return FileResponse(storage.original(a["storage_key"]), media_type=a["mime"], headers=headers)


@router.get("/assets/{asset_id}/preview")
def preview(
    asset_id: UUID,
    size: Annotated[str, Query(pattern="^(thumb|large)$")] = "thumb",
    page: Annotated[int, Query(ge=1, le=settings.max_pages)] = 1,
    user: User = Depends(current_user),
):
    """A WebP of the image or of one PDF page. Made on first use, then kept."""
    with conn() as c:
        a = get_asset(c, user, asset_id)
    name = "thumb" if size == "thumb" and page == 1 else f"{size}{page}"
    path = storage.preview(a["storage_key"], name)
    if not path.exists():
        part = path.with_name(f"{path.name}.{uuid4().hex}.part")  # several people may open the same page at once
        try:
            made = extract.make_preview(
                storage.original(a["storage_key"]),
                a["mime"],
                part,
                900 if size == "thumb" else 1800,
                page - 1,
            )
        except Exception:
            made = False
        if not made:
            part.unlink(missing_ok=True)
            raise HTTPException(404, "This file has no preview.")
        part.replace(path)
    return FileResponse(path, media_type="image/webp", headers=PRIVATE)
