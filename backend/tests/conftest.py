import io
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "postgresql://rightshelf:rightshelf@localhost:5432/rightshelf_test")
os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ.setdefault("MODELS_DIR", str(ROOT / "models"))
os.environ |= {"RUN_WORKER": "false", "ANSWER_ENGINE": "offline", "ADMIN_EMAIL": "", "ANTHROPIC_API_KEY": "", "OPENAI_MODEL": ""}

import psycopg  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402
from app.auth import hash_password  # noqa: E402
from app.config import settings  # noqa: E402
from app.ingest import worker  # noqa: E402
from app.main import app  # noqa: E402

FILES = ROOT / "demo" / "files"
PASSWORD = "correct horse battery"


@pytest.fixture(scope="session", autouse=True)
def database():
    assert "test" in settings.database_url, "Tests wipe their database, so its name must contain 'test'."
    with psycopg.connect(settings.database_url, autocommit=True) as c:
        for (name,) in c.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall():
            c.execute(psycopg.sql.SQL("DROP TABLE {} CASCADE").format(psycopg.sql.Identifier(name)))
    db.migrate()
    yield
    db.close()


@pytest.fixture(autouse=True)
def clean(database):
    with db.conn() as c:
        c.execute("TRUNCATE users, clients, projects, assets, conversations, login_failures CASCADE")


class World:
    """Two clients, one with a project, and people with different access."""

    def __init__(self):
        with db.conn() as c:
            one = lambda q, *a: c.execute(q, a).fetchone()["id"]  # noqa: E731
            self.sea = one("INSERT INTO clients (name) VALUES ('Sea Co') RETURNING id")
            self.tea = one("INSERT INTO clients (name) VALUES ('Tea Co') RETURNING id")
            self.spring = one("INSERT INTO projects (client_id, name) VALUES (%s, 'Spring') RETURNING id", self.sea)
            self.users = {}
            hashed = hash_password(PASSWORD)
            for who, admin, grants in (
                ("admin", True, []),
                ("sea_editor", False, [(self.sea, None, "editor")]),
                ("sea_viewer", False, [(self.sea, None, "viewer")]),
                ("spring_viewer", False, [(self.sea, self.spring, "viewer")]),
                ("tea_editor", False, [(self.tea, None, "editor")]),
                ("nobody", False, []),
            ):
                uid = self.users[who] = one(
                    "INSERT INTO users (email, name, password_hash, is_admin) VALUES (%s, %s, %s, %s) RETURNING id",
                    f"{who}@x.test", who, hashed, admin,
                )  # fmt: skip
                for client, project, role in grants:
                    one(
                        "INSERT INTO grants (user_id, client_id, project_id, role) VALUES (%s,%s,%s,%s) RETURNING id",
                        uid,
                        client,
                        project,
                        role,
                    )

    def sign_in(self, who: str) -> TestClient:
        t = TestClient(app, headers={"X-Requested-With": "rightshelf"})
        assert t.post("/api/login", json={"email": f"{who}@x.test", "password": PASSWORD}).status_code == 200
        return t

    def add(self, name: str, content: bytes, client=None, project=None, process=True) -> str:
        data = {"client_id": str(client or self.sea)} | ({"project_id": str(project)} if project else {})
        r = self.sign_in("admin").post("/api/assets", files={"file": (name, io.BytesIO(content))}, data=data)
        assert r.status_code == 201, r.text
        if process:
            worker.drain()
        return r.json()["id"]


@pytest.fixture
def world():
    return World()
