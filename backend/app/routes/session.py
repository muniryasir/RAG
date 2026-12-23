from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import auth, engines
from ..config import settings
from ..db import conn

router = APIRouter(tags=["session"])


class Login(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class PasswordChange(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)


@router.post("/login")
def login(body: Login, request: Request, response: Response):
    token = auth.login(body.email, body.password, request.client.host if request.client else "")
    response.set_cookie(
        auth.COOKIE,
        token,
        max_age=settings.session_days * 86400,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )
    return {"ok": True}


@router.post("/logout")
def logout(response: Response, rightshelf_session: str | None = Cookie(None)):
    if rightshelf_session:
        auth.logout(rightshelf_session)
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


@router.get("/me")
def me(user: auth.User = Depends(auth.current_user)):
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "is_admin": user.is_admin,
        "engine": engines.label(),
    }


@router.post("/me/password")
def change_password(body: PasswordChange, user: auth.User = Depends(auth.current_user), rightshelf_session: str = Cookie()):
    from argon2.exceptions import Argon2Error

    with conn() as c:
        row = c.execute("SELECT password_hash FROM users WHERE id = %s", (user.id,)).fetchone()
        try:
            auth._hasher.verify(row["password_hash"], body.current)
        except Argon2Error:
            raise HTTPException(422, "Your current password isn't right.") from None
        c.execute("UPDATE users SET password_hash = %s WHERE id = %s", (auth.hash_password(body.new), user.id))
        # Sign out everywhere else.
        c.execute(
            "DELETE FROM sessions WHERE user_id = %s AND token_hash <> %s",
            (user.id, auth._digest(rightshelf_session)),
        )
    return {"ok": True}
