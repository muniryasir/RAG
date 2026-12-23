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
            if path in ("/api/login", "/api/logout", "/api/health"):
                continue
            url = path.replace("{", "").replace("}", "")
            for name in ("asset_id", "conversation_id", "user_id", "client_id", "project_id"):
                url = url.replace(name, str(world.sea))
            assert t.request(method, url, json={}).status_code == 401, f"{method} {path}"


def test_requests_from_other_sites_are_refused(world):
    t = world.sign_in("admin")
    assert t.post("/api/admin/clients", json={"name": "Forged"}, headers={"X-Requested-With": ""}).status_code == 403


def test_repeated_wrong_passwords_are_slowed_down(world):
    t = TestClient(app, headers=HEAD)
    codes = [t.post("/api/login", json={"email": "admin@x.test", "password": "wrong"}).status_code for _ in range(9)]
    assert codes == [401] * 8 + [429]
    assert t.post("/api/login", json={"email": "admin@x.test", "password": PASSWORD}).status_code == 429
    assert t.post("/api/login", json={"email": "sea_editor@x.test", "password": PASSWORD}).status_code == 200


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
