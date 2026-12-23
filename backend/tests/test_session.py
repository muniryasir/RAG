import asyncio
from concurrent.futures import ThreadPoolExecutor

from conftest import PASSWORD
from fastapi.testclient import TestClient

from app.main import app

HEAD = {"X-Requested-With": "rightshelf"}


def test_sign_in_and_out(world):
    t = world.sign_in("admin")
    cookie = t.cookies["rightshelf_session"]
    assert t.get("/api/me").json()["email"] == "admin@x.test"
    t.post("/api/logout")
    assert TestClient(app, cookies={"rightshelf_session": cookie}).get("/api/me").status_code == 401


def test_nothing_works_signed_out(world):
    t = TestClient(app, headers=HEAD)
    for path, spec in app.openapi()["paths"].items():
        for method in spec:
            if path in ("/api/login", "/api/logout", "/api/health") or path.startswith("/api/share/"):
                continue
            url = path.replace("{", "").replace("}", "")
            for name in ("asset_id", "conversation_id", "user_id", "client_id", "project_id"):
                url = url.replace(name, str(world.sea))
            assert t.request(method, url, json={}).status_code == 401, f"{method} {path}"


def test_requests_from_other_sites_are_refused(world):
    t = world.sign_in("admin")
    assert t.post("/api/admin/clients", json={"name": "Forged"}, headers={"X-Requested-With": ""}).status_code == 403


def test_repeated_wrong_passwords_are_slowed_down(world):
    owner = world.sign_in("admin")
    stranger = TestClient(app, headers=HEAD)

    def attempt(t, password, who="admin"):
        return t.post("/api/login", json={"email": f"{who}@x.test", "password": password}).status_code

    with ThreadPoolExecutor(8) as pool:  # guesses in parallel count too
        codes = list(pool.map(lambda _: attempt(TestClient(app, headers=HEAD), "wrong"), range(16)))
    assert sorted(codes) == [401] * 10 + [429] * 6
    assert attempt(stranger, PASSWORD) == 429
    assert attempt(stranger, PASSWORD, "sea_editor") == 200
    assert attempt(owner, PASSWORD) == 200  # the owner's own browser is not locked out


def test_signed_out_and_oversized_uploads_stop_before_the_body(world):
    async def upload(headers):
        sent, read = [], []

        async def receive():
            read.append(1)
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(m):
            sent.append(m)

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/assets",
            "headers": headers,
            "query_string": b"",
            "http_version": "1.1",
            "app": app,
        }
        await app(scope, receive, send)
        return sent[0]["status"], len(read)

    assert asyncio.run(upload([(b"content-length", b"5000")])) == (401, 1)
    assert asyncio.run(upload([(b"content-length", b"400000000")])) == (413, 0)


def test_cookies_of_other_apps_do_not_block_uploads(world):
    t = world.sign_in("sea_editor")
    cookie = 'prefs={"theme":"dark"}; a b=1; rightshelf_session=' + t.cookies["rightshelf_session"]
    t.cookies.clear()
    r = t.post("/api/assets", files={"file": ("n.md", b"hello there")}, data={"client_id": str(world.sea)}, headers={"cookie": cookie})
    assert r.status_code == 201, r.text


def test_disabling_someone_signs_them_out(world):
    t, admin = world.sign_in("sea_editor"), world.sign_in("admin")
    assert admin.patch(f"/api/admin/users/{world.users['sea_editor']}", json={"disabled": True}).status_code == 200
    assert t.get("/api/me").status_code == 401
    assert t.post("/api/login", json={"email": "sea_editor@x.test", "password": PASSWORD}).status_code == 401
    assert admin.patch(f"/api/admin/users/{world.users['admin']}", json={"is_admin": False}).status_code == 422


def test_changing_a_password_keeps_only_this_session(world):
    here, there = world.sign_in("sea_editor"), world.sign_in("sea_editor")
    assert here.post("/api/me/password", json={"current": "nope", "new": "another long one"}).status_code == 422
    assert here.post("/api/me/password", json={"current": PASSWORD, "new": "short"}).status_code == 422
    assert here.post("/api/me/password", json={"current": PASSWORD, "new": "another long one"}).status_code == 200
    assert here.get("/api/me").status_code == 200 and there.get("/api/me").status_code == 401
