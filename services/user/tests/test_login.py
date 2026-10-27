from fastapi.testclient import TestClient

from app import dal
from app.main import app
from stayshare_common.auth import decode_token, hash_password

HASH = hash_password("password123")


def fake_credentials(monkeypatch, found=True):
    async def _get(role, email):
        return ("11111111-1111-4111-8111-111111111111", HASH) if found else None

    monkeypatch.setattr(dal, "get_credentials", _get)


def test_login_ok(monkeypatch):
    fake_credentials(monkeypatch)
    res = TestClient(app).post("/auth/login", json={"email": "guest1@stayshare.dev", "password": "password123",
                                                    "role": "guest"})
    assert res.status_code == 200
    body = res.json()
    assert body["actor_id"] == "guest:11111111-1111-4111-8111-111111111111"
    assert decode_token(body["access_token"]).role == "guest"


def test_login_wrong_password(monkeypatch):
    fake_credentials(monkeypatch)
    res = TestClient(app).post("/auth/login", json={"email": "guest1@stayshare.dev", "password": "nope",
                                                    "role": "guest"})
    assert res.status_code == 401 and res.json()["error"]["code"] == "UNAUTHENTICATED"


def test_login_unknown_user(monkeypatch):
    fake_credentials(monkeypatch, found=False)
    res = TestClient(app).post("/auth/login", json={"email": "x@y.z", "password": "p", "role": "host"})
    assert res.status_code == 401


def test_login_validation():
    res = TestClient(app).post("/auth/login", json={"email": "x@y.z", "password": "p", "role": "admin"})
    assert res.status_code == 400 and res.json()["error"]["code"] == "VALIDATION_ERROR"
