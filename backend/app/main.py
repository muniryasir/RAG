from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from . import db
from .auth import hash_password, same_site
from .config import settings
from .ingest import worker
from .routes import admin, library, session, talk


def first_admin() -> None:
    if settings.admin_email and settings.admin_password:
        with db.conn() as c:
            if not c.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                c.execute(
                    "INSERT INTO users (email, name, password_hash, is_admin) VALUES (%s, 'Admin', %s, true)",
                    (settings.admin_email.strip().lower(), hash_password(settings.admin_password)),
                )


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.migrate()
    first_admin()
    if settings.run_worker:
        worker.start()
    yield
    worker.stop()
    db.close()


app = FastAPI(
    title="Rightshelf API",
    lifespan=lifespan,
    dependencies=[Depends(same_site)],
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    redoc_url=None,
)
for r in (session.router, library.router, talk.router, admin.router):
    app.include_router(r, prefix="/api")


@app.get("/api/health")
def health():
    with db.conn() as c:
        c.execute("SELECT 1")
    return {"ok": True}
