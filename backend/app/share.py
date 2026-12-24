"""Links for people without an account, such as a client who has to approve a picture.

A link shows only the chosen files, in the version that was chosen: title and preview, and the file itself if downloads
are allowed. Cards and rights stay inside. A file is shown only while the link's maker may still edit it, so a link
ends together with their access.
"""

import hashlib
import secrets
from uuid import UUID

from fastapi import HTTPException

from .access import visible
from .auth import User

GONE = "This link has ended or was never valid. Ask the person who sent it for a new one."


def digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def make(c, user: User, title: str, asset_ids: list[UUID], days: int, download: bool) -> str:
    edit, p = visible(user, role="editor")
    ids = list(dict.fromkeys(asset_ids))
    ok = c.execute(f"SELECT count(*) AS n FROM assets a WHERE a.id = ANY(%(ids)s) AND {edit}", {"ids": ids, **p}).fetchone()["n"]
    if ok != len(ids):
        raise HTTPException(403, "You can only share files that you can edit.")
    if c.execute("SELECT 1 FROM assets WHERE id = ANY(%s) AND status <> 'ready' LIMIT 1", (ids,)).fetchone():
        raise HTTPException(409, "One of these files is still being read or couldn't be read. Leave it out, or try again in a moment.")
    token = secrets.token_urlsafe(24)
    share = c.execute(
        "INSERT INTO shares (token_hash, title, download, created_by, expires_at)"
        " VALUES (%s, %s, %s, %s, now() + make_interval(days => %s)) RETURNING id",
        (digest(token), title, download, user.id, days),
    ).fetchone()["id"]
    with c.cursor() as cur:
        cur.executemany(
            "INSERT INTO share_assets (share_id, asset_id, ord, version) SELECT %s, id, %s, version FROM assets WHERE id = %s",
            [(share, i, a) for i, a in enumerate(ids)],
        )
    return token


_OF_VERSION = ("filename", "mime", "size", "storage_key", "width", "height", "pages", "duration")


def opened(c, token: str) -> tuple[dict, list[dict]]:
    """(link, files) as its maker's access allows right now, or 404."""
    s = c.execute(
        "SELECT s.*, u.email, u.name, u.is_admin FROM shares s JOIN users u ON u.id = s.created_by"
        " WHERE s.token_hash = %s AND s.expires_at > now() AND NOT u.disabled",
        (digest(token),),
    ).fetchone()
    if not s:
        raise HTTPException(404, GONE)
    edit, p = visible(User(s["created_by"], s["email"], s["name"], s["is_admin"]), role="editor")
    files = c.execute(
        f"SELECT a.id, a.title, a.kind, {', '.join(f'CASE WHEN v.version IS NULL THEN a.{k} ELSE v.{k} END AS {k}' for k in _OF_VERSION)}"
        " FROM share_assets sa JOIN assets a ON a.id = sa.asset_id"
        " LEFT JOIN asset_versions v ON v.asset_id = a.id AND v.version = sa.version"
        " WHERE sa.share_id = %(s)s AND (v.version IS NOT NULL OR a.version = sa.version)"
        f" AND {edit} ORDER BY sa.ord",
        {"s": s["id"], **p},
    ).fetchall()
    if not files:
        raise HTTPException(404, GONE)
    return s, files
