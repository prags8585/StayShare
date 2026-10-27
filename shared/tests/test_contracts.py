import re
from pathlib import Path

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from stayshare_common.app import create_service_app
from stayshare_common.auth import Actor, create_token, decode_token, hash_password, require_role, verify_password
from stayshare_common.errors import ApiError
from stayshare_common.topics import Topics, default_key

ROOT = Path(__file__).resolve().parents[2]


def test_topics_match_create_script():
    script = (ROOT / "infra" / "kafka" / "create_topics.sh").read_text()
    block = re.search(r"TOPICS=\((.*?)\)", script, re.S).group(1)
    assert set(block.split()) == set(Topics.ALL)


def test_key_rules():
    assert default_key("booking.pending", {"property_id": "p1"}, "t") == "p1"
    assert default_key("message.sent", {"thread_id": "th"}, "t") == "th"
    assert default_key("user.created", {"user_id": "u"}, "t") == "u"
    assert default_key("debate.round.0", {}, "trace") == "trace"


def test_password_and_token_roundtrip():
    h = hash_password("password123")
    assert verify_password("password123", h) and not verify_password("nope", h)
    actor = decode_token(create_token("guest:abc", "guest"))
    assert actor == Actor(actor_id="guest:abc", role="guest") and actor.id == "abc"


def test_bad_token_is_401():
    with pytest.raises(ApiError) as e:
        decode_token("garbage")
    assert e.value.status == 401 and e.value.code == "UNAUTHENTICATED"


def test_unknown_error_code_is_refused():
    with pytest.raises(ValueError):
        ApiError(418, "TEAPOT", "no")


@pytest.fixture
def client():
    from fastapi import APIRouter
    from pydantic import BaseModel

    r = APIRouter()

    class Body(BaseModel):
        n: int

    @r.post("/things/create")
    async def create(body: Body, actor: Actor = Depends(require_role("host"))):
        if body.n < 0:
            raise ApiError(409, "DATE_CONFLICT", "taken", {"n": body.n})
        return {"n": body.n, "by": actor.actor_id}

    return TestClient(create_service_app("test-service", [r]))


def test_health(client):
    res = client.get("/health")
    assert res.json() == {"status": "ok", "service": "test-service"}
    assert "x-trace-id" in res.headers


def test_error_body_shape_and_trace_echo(client):
    trace = "0b6c1f9e-6c55-4f8f-8a3e-2f0f1f4d5e66"
    host = {"Authorization": f"Bearer {create_token('host:h1', 'host')}", "X-Trace-Id": trace}
    res = client.post("/things/create", json={"n": -1}, headers=host)
    assert res.status_code == 409
    assert res.json() == {"error": {"code": "DATE_CONFLICT", "message": "taken", "details": {"n": -1},
                                    "trace_id": trace}}
    assert res.headers["x-trace-id"] == trace


def test_validation_is_400(client):
    host = {"Authorization": f"Bearer {create_token('host:h1', 'host')}"}
    res = client.post("/things/create", json={"n": "x"}, headers=host)
    assert res.status_code == 400 and res.json()["error"]["code"] == "VALIDATION_ERROR"


def test_auth_codes(client):
    assert client.post("/things/create", json={"n": 1}).status_code == 401
    guest = {"Authorization": f"Bearer {create_token('guest:g1', 'guest')}"}
    res = client.post("/things/create", json={"n": 1}, headers=guest)
    assert res.status_code == 403 and res.json()["error"]["code"] == "FORBIDDEN"
