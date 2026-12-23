from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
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
def login(body: Login, response: Response, rightshelf_device: str | None = Cookie(None)):
    token, device = auth.login(body.email, body.password, rightshelf_device)
    for name, value, days in ((auth.COOKIE, token, settings.session_days), (auth.DEVICE, device, 365)):
        response.set_cookie(name, value, max_age=days * 86400, httponly=True, samesite="lax", secure=settings.cookie_secure)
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
        "max_upload_mb": settings.max_upload_mb,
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
