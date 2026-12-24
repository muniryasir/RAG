import sys
import threading
from contextlib import asynccontextmanager

import anyio
import psycopg
from fastapi import Depends, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from . import db, models
from .auth import COOKIE, MIN_PASSWORD, hash_password, same_site, session_user
from .config import settings
from .ingest import worker
from .routes import admin, library, rights, session, shares, talk

if settings.admin_password and len(settings.admin_password) < MIN_PASSWORD:
    sys.exit(f"ADMIN_PASSWORD needs at least {MIN_PASSWORD} characters. Change it in .env and start again.")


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
    try:
        db.migrate()
        first_admin()
        threading.Thread(target=models.warm, daemon=True).start()
        if settings.run_worker:
            worker.start()
        yield
        worker.stop()
    finally:
        db.close()


class CheckBodyFirst:
    """Turns away large and signed-out requests before their body is read. FastAPI would read it all first."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD", "OPTIONS"):
            refused = await self.problem(scope)
            if refused:
                status, detail = refused
                await self.discard(scope, receive)
                return await JSONResponse({"detail": detail}, status, headers={"Connection": "close"})(scope, receive, send)
        return await self.app(scope, receive, send)

    async def discard(self, scope, receive) -> None:
        """Reads and drops a body of ordinary size, as browsers show a reply only after sending everything."""
        length = dict(scope["headers"]).get(b"content-length", b"0")
        if length.isdigit() and int(length) <= (settings.max_upload_mb + 5) * 1024 * 1024:
            with anyio.move_on_after(30):
                while (await receive()).get("more_body"):
                    pass

    async def problem(self, scope) -> tuple[int, str] | None:
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        upload = scope["path"] == "/api/assets" or (scope["path"].startswith("/api/assets/") and scope["path"].endswith("/versions"))
        length = headers.get("content-length", "")
        if "transfer-encoding" in headers and not length.isdigit():
            return 411, "The request needs a length."
        if length.isdigit() and int(length) > (settings.max_upload_mb + 1 if upload else 1) * 1024 * 1024:
            return 413, f"That file is larger than {settings.max_upload_mb} MB." if upload else "That is too long."
        if upload:
            token = Request(scope).cookies.get(COOKIE)  # reads past cookies of other sites on the same host
            if not await run_in_threadpool(session_user, token):
                return 401, "Sign in first."
        return None


app = FastAPI(
    title="Rightshelf API",
    lifespan=lifespan,
    dependencies=[Depends(same_site)],
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    redoc_url=None,
)
app.add_middleware(CheckBodyFirst)
for r in (session.router, library.router, rights.router, shares.router, talk.router, admin.router):
    app.include_router(r, prefix="/api")


@app.exception_handler(psycopg.DataError)
def not_storable(_: Request, __: psycopg.DataError):
    return JSONResponse({"detail": "The text has characters that can't be stored."}, 422)


@app.get("/api/health")
def health():
    with db.conn() as c:
        c.execute("SELECT 1")
    return {"ok": True}
