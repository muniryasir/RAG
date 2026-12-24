from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import chat, search
from ..access import visible
from ..auth import User, current_user
from ..db import conn

router = APIRouter(tags=["chat"])


class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: UUID | None = None
    # What a new conversation is about. Files go before a project, and a project before a client.
    client_id: UUID | None = None
    project_id: UUID | None = None
    asset_ids: list[UUID] = Field(default=[], max_length=50)


_LIST = """SELECT cv.id, cv.title, cv.updated_at, cv.client_id, cv.project_id, cv.about_files, cl.name AS client, pr.name AS project
    FROM conversations cv LEFT JOIN clients cl ON cl.id = cv.client_id LEFT JOIN projects pr ON pr.id = cv.project_id
    WHERE cv.user_id = %(me)s"""


def _with_files(c, user: User, rows: list[dict]) -> list[dict]:
    """Adds the files each conversation is about. Those the person can no longer open are only counted."""
    see, p = visible(user)
    files = c.execute(
        f"SELECT ca.conversation_id, a.id, a.title, a.kind, a.version > ca.version AS changed, {see} AS seen"
        " FROM conversation_assets ca JOIN assets a ON a.id = ca.asset_id WHERE ca.conversation_id = ANY(%(ids)s) ORDER BY ca.ord",
        {"ids": [r["id"] for r in rows], **p},
    ).fetchall()
    for r in rows:
        mine = [f for f in files if f["conversation_id"] == r["id"]]
        r["files"] = [{k: f[k] for k in ("id", "title", "kind", "changed")} for f in mine if f["seen"]]
        r["closed"] = r["about_files"] and not r["files"]
    return rows


def _own(c, user: User, conversation_id: UUID) -> dict:
    rows = c.execute(f"{_LIST} AND cv.id = %(id)s", {"me": user.id, "id": conversation_id}).fetchall()
    if not rows:
        raise HTTPException(404, "Conversation not found.")
    return _with_files(c, user, rows)[0]


@router.get("/conversations")
def conversations(asset_id: UUID | None = None, user: User = Depends(current_user)):
    """The person's own conversations, the latest first: all of them, or those about one file."""
    only = (
        " AND EXISTS (SELECT 1 FROM conversation_assets ca WHERE ca.conversation_id = cv.id AND ca.asset_id = %(asset)s)"
        if asset_id
        else ""
    )
    with conn() as c:
        rows = c.execute(f"{_LIST}{only} ORDER BY cv.updated_at DESC LIMIT 100", {"me": user.id, "asset": asset_id}).fetchall()
        return _with_files(c, user, rows)


@router.get("/conversations/{conversation_id}")
def conversation(conversation_id: UUID, user: User = Depends(current_user)):
    with conn() as c:
        return {**_own(c, user, conversation_id), "messages": chat.history(c, user, conversation_id)}


@router.delete("/conversations/{conversation_id}")
def forget(conversation_id: UUID, user: User = Depends(current_user)):
    with conn() as c:
        _own(c, user, conversation_id)
        c.execute("DELETE FROM conversations WHERE id = %s", (conversation_id,))
    return {"ok": True}


def _start(c, user: User, body: Ask) -> UUID:
    ids = list(dict.fromkeys(body.asset_ids))
    see, p = visible(user)
    if ids:
        if c.execute(f"SELECT count(*) AS n FROM assets a WHERE a.id = ANY(%(ids)s) AND {see}", {"ids": ids, **p}).fetchone()["n"] < len(
            ids
        ):
            raise HTTPException(404, "File not found.")
        body.client_id = body.project_id = None
    elif body.project_id:
        row = c.execute(
            f"SELECT client_id FROM (SELECT id AS project_id, client_id FROM projects) a WHERE a.project_id = %(id)s AND {see}",
            {"id": body.project_id, **p},
        ).fetchone()
        if not row:
            raise HTTPException(404, "Project not found.")
        body.client_id = row["client_id"]
    elif body.client_id and not user.is_admin:
        if not c.execute("SELECT 1 FROM grants WHERE user_id = %s AND client_id = %s", (user.id, body.client_id)).fetchone():
            raise HTTPException(404, "Client not found.")
    new = c.execute(
        "INSERT INTO conversations (user_id, client_id, project_id, about_files, title) VALUES (%s, %s, %s, %s, %s) RETURNING id",
        (user.id, body.client_id, body.project_id, bool(ids), body.question.strip()[:80]),
    ).fetchone()["id"]
    for i, a in enumerate(ids):
        c.execute("INSERT INTO conversation_assets SELECT %s, id, %s, version FROM assets WHERE id = %s", (new, i, a))
    return new


def _with_contracts(c, files: list[UUID]) -> list[UUID]:
    """The files and the contracts approved for them, which say who took a photo and what was agreed."""
    rows = c.execute("SELECT document_id FROM licence_assets WHERE asset_id = ANY(%s) AND linked AND approved", (files,)).fetchall()
    return list({*files, *(r["document_id"] for r in rows)})


@router.post("/ask")
def ask(body: Ask, user: User = Depends(current_user)):
    question = body.question.strip()
    if not question:
        raise HTTPException(422, "Type a question first.")
    with conn() as c:
        cv = _own(c, user, body.conversation_id or _start(c, user, body))
        if cv["closed"]:
            raise HTTPException(409, "The files of this conversation were deleted, or you can no longer open them. Start a new one.")
        files, filters = None, search.Filters(client_id=cv["client_id"], project_id=cv["project_id"])
        if cv["about_files"]:
            files = [f["id"] for f in cv["files"]]
            filters = search.Filters(asset_ids=_with_contracts(c, files))
            c.execute(
                "UPDATE conversation_assets ca SET version = a.version FROM assets a WHERE a.id = ca.asset_id AND ca.conversation_id = %s",
                (cv["id"],),
            )

    def events():
        yield {"type": "start", "conversation_id": cv["id"]}
        yield from chat.answer(user, cv["id"], question, filters, files)

    return chat.EventStream(events())


@router.get("/suggestions")
def suggestions(user: User = Depends(current_user)):
    """Starter questions built from files this person can open."""
    see, p = visible(user)
    with conn() as c:
        rows = c.execute(
            f"SELECT DISTINCT ON (a.client_id) a.title, cl.name AS client FROM assets a JOIN clients cl ON cl.id = a.client_id"
            f" WHERE a.kind = 'document' AND a.status = 'ready' AND {see} ORDER BY a.client_id, a.created_at DESC LIMIT 4",
            p,
        ).fetchall()
    return [f"What are the key points of “{r['title']}”?" for r in rows]
