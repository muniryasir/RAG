"""Passwords, sessions and the dependencies that protect every route."""

import hashlib
import secrets
from dataclasses import dataclass
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error
from fastapi import Cookie, Depends, Header, HTTPException, Request

from .config import settings
from .db import conn

COOKIE = "rightshelf_session"
MIN_PASSWORD = 10
_hasher = PasswordHasher()
# Checked when the email is unknown, so both cases take the same time.
_DUMMY = _hasher.hash("no such user")


@dataclass(frozen=True)
class User:
    id: UUID
    email: str
    name: str
    is_admin: bool


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD:
        raise HTTPException(422, f"Use a password of at least {MIN_PASSWORD} characters.")
    return _hasher.hash(password)


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def login(email: str, password: str, ip: str) -> str:
    """Returns a new session token, or raises 401 / 429."""
    email = email.strip().lower()
    with conn() as c:
        c.execute("DELETE FROM login_failures WHERE at < now() - interval '1 day'")
        n = c.execute(
            "SELECT count(*) FILTER (WHERE ip = %s) AS here, count(*) AS total FROM login_failures"
            " WHERE email = %s AND at > now() - interval '15 minutes'",
            (ip, email),
        ).fetchone()
        if n["here"] >= 8 or n["total"] >= 40:
            raise HTTPException(429, "Too many attempts. Wait 15 minutes and try again.")
        u = c.execute("SELECT id, password_hash, disabled FROM users WHERE email = %s", (email,)).fetchone()
    try:
        _hasher.verify(u["password_hash"] if u else _DUMMY, password)
        ok = bool(u) and not u["disabled"]
    except Argon2Error:
        ok = False
    with conn() as c:
        if ok:
            c.execute("DELETE FROM login_failures WHERE email = %s AND ip = %s", (email, ip))
            c.execute("DELETE FROM sessions WHERE expires_at < now()")
            token = secrets.token_urlsafe(32)
            c.execute(
                "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s, %s, now() + make_interval(days => %s))",
                (_digest(token), u["id"], settings.session_days),
            )
            return token
        c.execute("INSERT INTO login_failures (email, ip) VALUES (%s, %s)", (email, ip))
    raise HTTPException(401, "That email and password don't match.")


def logout(token: str) -> None:
    with conn() as c:
        c.execute("DELETE FROM sessions WHERE token_hash = %s", (_digest(token),))


def current_user(rightshelf_session: str | None = Cookie(None)) -> User:
    if rightshelf_session:
        with conn() as c:
            u = c.execute(
                "SELECT u.id, u.email, u.name, u.is_admin FROM sessions s JOIN users u ON u.id = s.user_id"
                " WHERE s.token_hash = %s AND s.expires_at > now() AND NOT u.disabled",
                (_digest(rightshelf_session),),
            ).fetchone()
        if u:
            return User(**u)
    raise HTTPException(401, "Sign in first.")


def admin_user(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "Only an admin can do this.")
    return user


def same_site(request: Request, x_requested_with: str | None = Header(None)) -> None:
    """A page on another site can't add this header without a CORS check, which stops forged requests."""
    if request.method not in ("GET", "HEAD", "OPTIONS") and x_requested_with != "rightshelf":
        raise HTTPException(403, "Missing request header.")
