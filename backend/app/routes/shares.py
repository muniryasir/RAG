from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field

from .. import share
from ..auth import User, current_user
from ..db import conn
from ..files import send_original, send_preview

router = APIRouter(tags=["shares"])
Token = Annotated[str, Path(max_length=100)]


class NewShare(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    asset_ids: list[UUID] = Field(min_length=1, max_length=200)
    days: int = Field(14, ge=1, le=90)
    download: bool = False


@router.post("/shares", status_code=201)
def make(body: NewShare, user: User = Depends(current_user)):
    """The token is in this reply only. It can't be shown again."""
    with conn() as c:
        return {"token": share.make(c, user, body.title.strip() or "Shared files", body.asset_ids, body.days, body.download)}


@router.get("/shares")
def mine(user: User = Depends(current_user)):
    """A person's own links. Admins see everybody's."""
    with conn() as c:
        return c.execute(
            "SELECT s.id, s.title, s.download, s.created_at, s.expires_at, s.expires_at <= now() AS ended, s.views, s.viewed_at,"
            " u.name AS by, (SELECT count(*) FROM share_assets sa WHERE sa.share_id = s.id) AS files"
            " FROM shares s JOIN users u ON u.id = s.created_by WHERE %s OR s.created_by = %s ORDER BY s.created_at DESC LIMIT 200",
            (user.is_admin, user.id),
        ).fetchall()


@router.delete("/shares/{share_id}")
def end(share_id: UUID, user: User = Depends(current_user)):
    with conn() as c:
        if not c.execute(
            "DELETE FROM shares WHERE id = %s AND (%s OR created_by = %s) RETURNING id", (share_id, user.is_admin, user.id)
        ).fetchone():
            raise HTTPException(404, "Link not found.")
    return {"ok": True}


# The routes below need no sign-in. The token is the key.


@router.get("/share/{token}")
def look(token: Token):
    with conn() as c:
        s, files = share.opened(c, token)
        c.execute("UPDATE shares SET views = views + 1, viewed_at = now() WHERE id = %s", (s["id"],))
    shown = ("id", "title", "kind", "mime", "size", "width", "height", "pages", "duration")
    return {
        "title": s["title"],
        "by": s["name"],
        "until": s["expires_at"],
        "download": s["download"],
        "files": [{k: f[k] for k in shown} for f in files],
    }


def _file(token: str, asset_id: UUID) -> tuple[dict, dict]:
    with conn() as c:
        s, files = share.opened(c, token)
    f = next((f for f in files if f["id"] == asset_id), None)
    if not f:
        raise HTTPException(404, share.GONE)
    return s, f


@router.get("/share/{token}/{asset_id}/preview")
def look_closer(
    request: Request,
    token: Token,
    asset_id: UUID,
    size: Annotated[str, Query(pattern="^(thumb|large)$")] = "thumb",
    page: Annotated[int, Query(ge=1)] = 1,
):
    return send_preview(request, _file(token, asset_id)[1], size, page)


@router.get("/share/{token}/{asset_id}/file")
def fetch(request: Request, token: Token, asset_id: UUID, inline: bool = False):
    s, f = _file(token, asset_id)
    if s["download"]:
        return send_original(request, f, inline)
    # Playing a recording needs the file itself, and the form says so. Everything else can be looked at as a preview.
    if inline and f["kind"] in ("video", "audio"):
        return send_original(request, f, inline, name=f["kind"])
    raise HTTPException(403, "Downloads are turned off for this link.")
