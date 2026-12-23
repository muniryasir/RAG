"""Links for people without an account, such as a client who has to approve a picture.

A link shows only the chosen files: their title and preview, and the file itself if downloads are allowed. Cards,
contracts and rights stay inside. It works only while its maker may still edit every file it shows, so it ends
together with their access.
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
    token = secrets.token_urlsafe(24)
    share = c.execute(
        "INSERT INTO shares (token_hash, title, download, created_by, expires_at)"
        " VALUES (%s, %s, %s, %s, now() + make_interval(days => %s)) RETURNING id",
        (digest(token), title, download, user.id, days),
    ).fetchone()["id"]
    with c.cursor() as cur:
        cur.executemany("INSERT INTO share_assets VALUES (%s, %s, %s)", [(share, a, i) for i, a in enumerate(ids)])
    return token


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
        f"SELECT a.* FROM share_assets sa JOIN assets a ON a.id = sa.asset_id"
        f" WHERE sa.share_id = %(s)s AND a.status = 'ready' AND {edit} ORDER BY sa.ord",
        {"s": s["id"], **p},
    ).fetchall()
    if not files:
        raise HTTPException(404, GONE)
    return s, files
