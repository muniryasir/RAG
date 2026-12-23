from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from psycopg import errors
from pydantic import BaseModel, Field

from ..auth import User, admin_user, hash_password
from ..db import conn

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(admin_user)])


class Name(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class Grant(BaseModel):
    client_id: UUID
    project_id: UUID | None = None
    role: str = Field(pattern="^(viewer|editor)$")


class NewUser(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(max_length=200)
    is_admin: bool = False
    grants: list[Grant] = Field(default=[], max_length=500)


class UserChange(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    password: str | None = Field(None, max_length=200)
    is_admin: bool | None = None
    disabled: bool | None = None
    grants: list[Grant] | None = Field(None, max_length=500)


def _set_grants(c, user_id: UUID, grants: list[Grant]) -> None:
    c.execute("DELETE FROM grants WHERE user_id = %s", (user_id,))
    try:
        for g in grants:
            c.execute(
                "INSERT INTO grants (user_id, client_id, project_id, role) VALUES (%s,%s,%s,%s)",
                (user_id, g.client_id, g.project_id, g.role),
            )
    except errors.ForeignKeyViolation:
        raise HTTPException(422, "One of those clients or projects no longer exists.") from None
    except errors.UniqueViolation:
        raise HTTPException(422, "The same client or project is listed twice.") from None


@router.get("/users")
def users():
    with conn() as c:
        rows = c.execute("SELECT id, email, name, is_admin, disabled, created_at FROM users ORDER BY name").fetchall()
        grants = c.execute(
            "SELECT g.user_id, g.client_id, g.project_id, g.role, cl.name AS client, p.name AS project FROM grants g"
            " JOIN clients cl ON cl.id = g.client_id LEFT JOIN projects p ON p.id = g.project_id ORDER BY cl.name, p.name NULLS FIRST"
        ).fetchall()
    for r in rows:
        r["grants"] = [{k: v for k, v in g.items() if k != "user_id"} for g in grants if g["user_id"] == r["id"]]
    return rows


@router.post("/users", status_code=201)
def add_user(body: NewUser):
    with conn() as c:
        try:
            row = c.execute(
                "INSERT INTO users (email, name, password_hash, is_admin) VALUES (%s,%s,%s,%s) RETURNING id",
                (body.email.lower(), body.name.strip(), hash_password(body.password), body.is_admin),
            ).fetchone()
        except errors.UniqueViolation:
            raise HTTPException(409, "Someone already uses that email.") from None
        _set_grants(c, row["id"], body.grants)
    return row


@router.patch("/users/{user_id}")
def change_user(user_id: UUID, body: UserChange, me: User = Depends(admin_user)):
    if user_id == me.id and (body.is_admin is False or body.disabled):
        raise HTTPException(422, "You can't remove your own admin access.")
    with conn() as c:
        if not c.execute("SELECT 1 FROM users WHERE id = %s FOR UPDATE", (user_id,)).fetchone():
            raise HTTPException(404, "Person not found.")
        for col in ("name", "is_admin", "disabled"):
            if (v := getattr(body, col)) is not None:
                c.execute(f"UPDATE users SET {col} = %s WHERE id = %s", (v, user_id))
        if body.password:
            c.execute("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(body.password), user_id))
        if body.password and user_id != me.id or body.disabled:
            c.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))
        if body.grants is not None:
            _set_grants(c, user_id, body.grants)
    return {"ok": True}


@router.post("/clients", status_code=201)
def add_client(body: Name):
    with conn() as c:
        try:
            return c.execute("INSERT INTO clients (name) VALUES (%s) RETURNING id, name", (body.name.strip(),)).fetchone()
        except errors.UniqueViolation:
            raise HTTPException(409, "There is already a client with that name.") from None


@router.post("/clients/{client_id}/projects", status_code=201)
def add_project(client_id: UUID, body: Name):
    with conn() as c:
        try:
            return c.execute(
                "INSERT INTO projects (client_id, name) VALUES (%s, %s) RETURNING id, name",
                (client_id, body.name.strip()),
            ).fetchone()
        except errors.UniqueViolation:
            raise HTTPException(409, "That client already has a project with that name.") from None
        except errors.ForeignKeyViolation:
            raise HTTPException(404, "Client not found.") from None


@router.delete("/clients/{client_id}")
def remove_client(client_id: UUID):
    return _remove("clients", client_id)


@router.delete("/projects/{project_id}")
def remove_project(project_id: UUID):
    return _remove("projects", project_id)


def _remove(table: str, row_id: UUID):
    with conn() as c:
        try:
            c.execute(f"DELETE FROM {table} WHERE id = %s", (row_id,))
        except errors.ForeignKeyViolation:
            raise HTTPException(409, "Move or delete its files first.") from None
    return {"ok": True}
