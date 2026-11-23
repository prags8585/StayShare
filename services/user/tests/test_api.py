"""Guest + host CRUD, validation, authorisation and events (Phase 2 DoD: CRUD, validation errors, 403)."""

import uuid

from stayshare_common.auth import create_token


def email() -> str:
    return f"t-{uuid.uuid4().hex[:10]}@test.dev"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


GUEST = {"first_name": "Ada", "last_name": "Lovelace", "password": "password123", "phone": "+1 408 555 0100",
         "location": "San Jose", "preferences": {"max_price": 200}}


async def make_guest(client, **over):
    res = await client.post("/guests/create", json={**GUEST, "email": email(), **over})
    assert res.status_code == 201, res.text
    return res.json()


async def login(client, role, em, pw="password123") -> str:
    res = await client.post("/auth/login", json={"email": em, "password": pw, "role": role})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


async def test_guest_create_login_get_update_delete(client, db, published):
    g = await make_guest(client)
    assert g["saved_properties_count"] == 0 and g["booking_count"] == 0 and "password_hash" not in g
    assert g["preferences"] == {"max_price": 200}
    created = [e for e, _ in published if e.event_type == "user.created"]
    assert created and created[0].payload["user_id"] == g["guest_id"] and created[0].payload["role"] == "guest"

    token = await login(client, "guest", g["email"])  # bcrypt hash works with /auth/login
    res = await client.post("/guests/get", json={"guest_id": g["guest_id"]}, headers=auth(token))
    assert res.status_code == 200 and res.json()["email"] == g["email"]

    res = await client.post("/guests/update", json={"guest_id": g["guest_id"], "location": "Oakland"},
                            headers=auth(token))
    assert res.status_code == 200 and res.json()["location"] == "Oakland"
    assert res.json()["first_name"] == "Ada"  # untouched fields stay
    updated = [e for e, _ in published if e.event_type == "user.updated"]
    assert updated[-1].payload["changed_fields"] == ["location"]

    res = await client.post("/guests/delete", json={"guest_id": g["guest_id"]}, headers=auth(token))
    assert res.json() == {"deleted": True}
    res = await client.post("/guests/get", json={"guest_id": g["guest_id"]}, headers=auth(token))
    assert res.status_code == 404
    res = await client.post("/auth/login", json={"email": g["email"], "password": "password123", "role": "guest"})
    assert res.status_code == 401  # soft deleted accounts cannot log in


async def test_validation_errors(client, db, published):
    bad = [{**GUEST, "email": "not-an-email"}, {**GUEST, "email": email(), "password": "short"},
           {**GUEST, "email": email(), "phone": "abc"}, {k: v for k, v in GUEST.items() if k != "first_name"}]
    for body in bad:
        res = await client.post("/guests/create", json=body)
        assert res.status_code == 400 and res.json()["error"]["code"] == "VALIDATION_ERROR", body
    assert published == []  # nothing is published for rejected input


async def test_duplicate_email_is_422(client, db, published):
    g = await make_guest(client)
    res = await client.post("/guests/create", json={**GUEST, "email": g["email"].upper()})
    assert res.status_code == 422 and res.json()["error"]["code"] == "UNPROCESSABLE"


async def test_guest_cannot_edit_or_delete_someone_else(client, db, published):
    a, b = await make_guest(client), await make_guest(client)
    tok_b = create_token(f"guest:{b['guest_id']}", "guest")
    res = await client.post("/guests/update", json={"guest_id": a["guest_id"], "location": "X"}, headers=auth(tok_b))
    assert res.status_code == 403 and res.json()["error"]["code"] == "FORBIDDEN"
    res = await client.post("/guests/delete", json={"guest_id": a["guest_id"]}, headers=auth(tok_b))
    assert res.status_code == 403
    res = await client.post("/guests/get", json={"guest_id": a["guest_id"]}, headers=auth(tok_b))
    assert res.status_code == 403  # guests cannot read each other


async def test_requires_token(client, db):
    res = await client.post("/guests/get", json={"guest_id": str(uuid.uuid4())})
    assert res.status_code == 401 and res.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_host_create_get_update_and_403(client, db, published):
    res = await client.post("/hosts/create", json={"name": "Grace Host", "email": email(), "password": "password123"})
    assert res.status_code == 201
    h = res.json()
    assert h["verification_status"] == "UNVERIFIED" and h["access_level"] == "STANDARD"
    tok = await login(client, "host", h["email"])

    res = await client.post("/hosts/update", json={"host_id": h["host_id"], "name": "Grace H."}, headers=auth(tok))
    assert res.status_code == 200 and res.json()["name"] == "Grace H."
    res = await client.post("/hosts/get", json={"host_id": h["host_id"]}, headers=auth(tok))
    assert res.status_code == 200

    other = await client.post("/hosts/create", json={"name": "Other", "email": email(), "password": "password123"})
    tok_other = await login(client, "host", other.json()["email"])
    res = await client.post("/hosts/update", json={"host_id": h["host_id"], "name": "Hacked"}, headers=auth(tok_other))
    assert res.status_code == 403
    res = await client.post("/hosts/get", json={"host_id": str(uuid.uuid4())}, headers=auth(tok))
    assert res.status_code == 404


async def test_guest_search_is_host_only_and_paginated(client, db, published):
    g = await make_guest(client, last_name="Zzyzx" + uuid.uuid4().hex[:4])
    guest_tok = create_token(f"guest:{g['guest_id']}", "guest")
    res = await client.post("/guests/search", json={"query": "Zzyzx"}, headers=auth(guest_tok))
    assert res.status_code == 403

    host = await client.post("/hosts/create", json={"name": "H", "email": email(), "password": "password123"})
    host_tok = create_token(f"host:{host.json()['host_id']}", "host")
    res = await client.post("/guests/search", json={"query": g["last_name"], "page": 1, "page_size": 5},
                            headers=auth(host_tok))
    body = res.json()
    assert res.status_code == 200 and body["total"] == 1 and body["items"][0]["guest_id"] == g["guest_id"]
    res = await client.post("/guests/search", json={"page_size": 500}, headers=auth(host_tok))
    assert res.status_code == 400


async def test_seed_account_login(client, db):
    token = await login(client, "guest", "guest1@stayshare.dev")  # seeded by `make seed`
    assert token
