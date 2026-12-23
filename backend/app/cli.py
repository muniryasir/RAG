"""Commands:

python -m app.cli models                        download the search models
python -m app.cli admin EMAIL NAME [PASSWORD]   add an admin, or reset one's password
python -m app.cli evaluate [FILE]               measure the search on the demo files
python -m app.cli demo                          add the demo agency (three clients, four people, 36 files)
"""

import getpass
import secrets
import shutil
import sys
from pathlib import Path

from . import db, evaluate, models, storage
from .auth import hash_password
from .ingest import extract, worker

DEMO = Path(__file__).resolve().parents[2] / "demo" / "files"
PROJECTS = {
    "Skerrow Travel": (
        "skerrow-travel",
        "Spring Coast Campaign",
        ("bay-", "mountain-", "below-", "Photo licence", "Blue Fathom", "Spring", "Voice"),
    ),
    "Larkmere Tea": ("larkmere-tea", "Autumn Range 2026", ("white-", "green-", "silver-", "yellow-", "Night", "Product", "Autumn")),
    "Gablewick Homes": (
        "gablewick-homes",
        "New Brochure",
        ("blue-door", "thatched-", "brick-", "Property", "Show home", "Kick-off"),
    ),
}
PEOPLE = [
    # name, email, admin, [(client, whole client?, role)]
    ("Marcus Rye", "marcus@demo.example", True, []),
    ("Leila Osei", "leila@demo.example", False, [("Skerrow Travel", True, "editor"), ("Gablewick Homes", True, "editor")]),
    ("Tomás Vidal", "tomas@demo.example", False, [("Larkmere Tea", True, "editor")]),
    ("Priya Nair (client)", "priya@demo.example", False, [("Skerrow Travel", False, "viewer")]),
]


def add_admin(email: str, name: str, password: str | None = None) -> None:
    password = password or getpass.getpass("Password (at least 10 characters): ")
    with db.conn() as c:
        c.execute(
            "INSERT INTO users (email, name, password_hash, is_admin) VALUES (%s, %s, %s, true) ON CONFLICT (email)"
            " DO UPDATE SET password_hash = excluded.password_hash, is_admin = true, disabled = false",
            (email.strip().lower(), name, hash_password(password)),
        )
    print(f"{email} can sign in as an admin.")


def add_demo() -> None:
    password = secrets.token_urlsafe(9)
    with db.conn() as c:
        if c.execute("SELECT 1 FROM clients WHERE name = ANY(%s)", (list(PROJECTS),)).fetchone():
            sys.exit("The demo is already there.")
        places, n = {}, 0
        for client, (folder, project, inside) in PROJECTS.items():
            cid = c.execute("INSERT INTO clients (name) VALUES (%s) RETURNING id", (client,)).fetchone()["id"]
            pid = c.execute("INSERT INTO projects (client_id, name) VALUES (%s, %s) RETURNING id", (cid, project)).fetchone()["id"]
            places[client] = (cid, pid)
            for path in sorted((DEMO / folder).iterdir()):
                n += 1
                key = storage.save(path.open("rb"))
                kind, mime = extract.sniff(storage.original(key[0]), path.name)
                title = path.stem.replace("-", " ") if kind == "image" else path.stem
                c.execute(
                    "INSERT INTO assets (client_id, project_id, kind, title, filename, mime, storage_key, size, sha256, created_at)"
                    # Spread over the last days in a mixed order, so the first page shows all three clients.
                    " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s, now() - make_interval(hours => %s))",
                    (
                        cid,
                        pid if path.name.startswith(inside) else None,
                        kind,
                        title[:1].upper() + title[1:],
                        path.name,
                        mime,
                        *key,
                        n * 13 % 37 * 5,
                    ),
                )
        hashed = hash_password(password)
        for name, email, admin, grants in PEOPLE:
            uid = c.execute(
                "INSERT INTO users (email, name, password_hash, is_admin) VALUES (%s,%s,%s,%s) RETURNING id",
                (email, name, hashed, admin),
            ).fetchone()["id"]
            for client, whole, role in grants:
                cid, pid = places[client]
                c.execute(
                    "INSERT INTO grants (user_id, client_id, project_id, role) VALUES (%s,%s,%s,%s)",
                    (uid, cid, None if whole else pid, role),
                )
    print("Reading the demo files (about a minute)...")
    worker.drain()
    with db.conn() as c:  # Marcus has checked every contract but one, so the demo shows both states.
        c.execute(
            "UPDATE licences l SET confirmed_at = now(), confirmed_by = (SELECT id FROM users WHERE email = 'marcus@demo.example')"
            " FROM assets a WHERE a.id = l.document_id AND a.title NOT LIKE 'Show home%'"
        )
        c.execute(
            "UPDATE licence_assets SET approved = true FROM licences l"
            " WHERE l.document_id = licence_assets.document_id AND l.confirmed_at IS NOT NULL"
        )
    print("\nDemo ready. Sign in with any of these, all with the password: " + password)
    for name, email, admin, grants in PEOPLE:
        what = "admin, sees everything" if admin else ", ".join(f"{g[0]}{'' if g[1] else ' (one project)'}: {g[2]}" for g in grants)
        print(f"  {email:22} {name} - {what}")


def main() -> None:
    try:
        run(sys.argv[1:])
    finally:
        db.close()


def run(args: list[str]) -> None:
    if args[:1] == ["models"]:
        models.download()
        print("Models ready.")
    elif args[:1] == ["admin"] and len(args) in (3, 4):
        db.migrate()
        add_admin(*args[1:])
    elif args == ["demo"]:
        if not shutil.which("tesseract"):
            sys.exit("Install Tesseract first: it reads the scanned files.")
        db.migrate()
        add_demo()
    elif args[:1] == ["evaluate"] and len(args) < 3:
        text = evaluate.report(evaluate.run(evaluate.load(DEMO.parent / "questions.yaml")))
        if len(args) == 2:
            Path(args[1]).write_text(text, "utf-8")
        print(text)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
