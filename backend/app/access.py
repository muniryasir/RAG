"""Who may see what. Every query that returns a file, a passage or an answer uses `visible`.

The rule sits inside the SQL rather than being applied to the results. A hidden file therefore can't push
visible ones out of a top-10 list, and its text never reaches the answer engine.
"""

from uuid import UUID

from fastapi import HTTPException

from .auth import User


def visible(user: User, alias: str = "a", role: str = "viewer") -> tuple[str, dict]:
    """SQL condition (and its parameters) for rows with client_id and project_id that `user` may use."""
    if user.is_admin:
        return "true", {}
    editor = "AND g.role = 'editor'" if role == "editor" else ""
    return (
        f"EXISTS (SELECT 1 FROM grants g WHERE g.user_id = %(viewer_id)s AND g.client_id = {alias}.client_id"
        f" AND (g.project_id IS NULL OR g.project_id = {alias}.project_id) {editor})",
        {"viewer_id": user.id},
    )


def get_asset(c, user: User, asset_id: UUID, role: str = "viewer") -> dict:
    """The asset, or 404 if it doesn't exist or is hidden (the same answer for both), or 403 for a viewer."""
    see, p = visible(user)
    edit, _ = visible(user, role="editor")
    row = c.execute(
        f"SELECT a.*, cl.name AS client, pr.name AS project, {edit} AS can_edit FROM assets a"
        f" JOIN clients cl ON cl.id = a.client_id LEFT JOIN projects pr ON pr.id = a.project_id"
        f" WHERE a.id = %(id)s AND {see}",
        {"id": asset_id, **p},
    ).fetchone()
    if not row:
        raise HTTPException(404, "File not found.")
    if role == "editor" and not row["can_edit"]:
        raise HTTPException(403, "You can view this file but not change it.")
    return row


def check_place(c, user: User, client_id: UUID, project_id: UUID | None) -> None:
    """Raises unless `user` may add files to this client / project."""
    ok = c.execute(
        "SELECT 1 FROM clients cl LEFT JOIN projects p ON p.client_id = cl.id AND p.id = %(p)s::uuid"
        " WHERE cl.id = %(c)s AND (%(p)s::uuid IS NULL OR p.id IS NOT NULL)",
        {"c": client_id, "p": project_id},
    ).fetchone()
    if ok and not user.is_admin:
        ok = c.execute(
            "SELECT 1 FROM grants WHERE user_id = %s AND client_id = %s AND role = 'editor' AND (project_id IS NULL OR project_id = %s)",
            (user.id, client_id, project_id),
        ).fetchone()
    if not ok:
        raise HTTPException(403, "You can't add files there.")
