from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import chat, search
from ..access import visible
from ..auth import User, current_user
from ..db import conn

router = APIRouter(tags=["chat"])


class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: UUID | None = None
    client_id: UUID | None = None


def _own(c, user: User, conversation_id: UUID) -> dict:
    row = c.execute(
        "SELECT cv.id, cv.title, cv.client_id, cl.name AS client FROM conversations cv LEFT JOIN clients cl ON cl.id = cv.client_id"
        " WHERE cv.id = %s AND cv.user_id = %s",
        (conversation_id, user.id),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Conversation not found.")
    return row


@router.get("/conversations")
def conversations(user: User = Depends(current_user)):
    with conn() as c:
        return c.execute(
            "SELECT id, title, updated_at FROM conversations WHERE user_id = %s ORDER BY updated_at DESC LIMIT 100",
            (user.id,),
        ).fetchall()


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


@router.post("/ask")
def ask(body: Ask, user: User = Depends(current_user)):
    question = body.question.strip()
    if not question:
        raise HTTPException(422, "Type a question first.")
    with conn() as c:
        if body.conversation_id:
            cv = _own(c, user, body.conversation_id)
        else:
            if body.client_id and not user.is_admin:
                ok = c.execute("SELECT 1 FROM grants WHERE user_id = %s AND client_id = %s", (user.id, body.client_id)).fetchone()
                if not ok:
                    raise HTTPException(404, "Client not found.")
            cv = c.execute(
                "INSERT INTO conversations (user_id, client_id, title) VALUES (%s, %s, %s) RETURNING id, client_id",
                (user.id, body.client_id, question[:80]),
            ).fetchone()

    def events():
        yield {"type": "start", "conversation_id": cv["id"]}
        yield from chat.answer(user, cv["id"], question, search.Filters(client_id=cv["client_id"]))

    return StreamingResponse(
        chat.sse(events()),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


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
