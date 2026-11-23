"""CRUD, validation, ownership (403) and optimistic locking. Phase 2 DoD: 'CRUD + validation errors + 403'."""

import uuid

from tests.conftest import make_body


async def create(client, host, **over):
    res = await client.post("/properties/create", json=make_body(**over), headers=host["h"])
    assert res.status_code == 201, res.text
    return res.json()


async def test_create_get_roundtrip(client, actors, published):
    host = await actors.host()
    p = await create(client, host)
    assert p["host_id"] == host["id"] and p["version"] == 1 and p["status"] == "ACTIVE"
    assert p["amenities"] == ["kitchen", "wifi"] and p["rating"] is None and p["review_count"] == 0

    res = await client.post("/properties/get", json={"property_id": p["property_id"]}, headers=host["h"])
    assert res.status_code == 200 and res.json()["title"] == p["title"]
    assert res.json()["host"]["host_id"] == host["id"]  # host summary is embedded
    assert res.headers["X-Cache"] in ("HIT", "MISS", "BYPASS")

    ev = [e for e, key in published if e.event_type == "property.created"]
    assert len(ev) == 1 and ev[0].payload["property_id"] == p["property_id"] and ev[0].payload["version"] == 1
    assert [k for e, k in published if e.event_type == "property.created"] == [p["property_id"]]  # key = property_id


async def test_validation_errors(client, actors, published):
    host = await actors.host()
    bad = [make_body(nightly_price=0), make_body(nightly_price=-5), make_body(capacity=0),
           make_body(property_type="CASTLE"), make_body(amenities=["wifi", "jacuzzi"]),
           make_body(title="ab"), {k: v for k, v in make_body().items() if k != "city"},
           make_body(latitude=123)]
    for body in bad:
        res = await client.post("/properties/create", json=body, headers=host["h"])
        assert res.status_code == 400 and res.json()["error"]["code"] == "VALIDATION_ERROR", body
    assert published == []


async def test_roles_and_auth(client, actors, published):
    guest = await actors.guest()
    res = await client.post("/properties/create", json=make_body(), headers=guest["h"])
    assert res.status_code == 403 and res.json()["error"]["code"] == "FORBIDDEN"
    res = await client.post("/properties/create", json=make_body())
    assert res.status_code == 401 and res.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_update_with_version_and_non_owner_403(client, actors, published):
    host, other = await actors.host(), await actors.host()
    p = await create(client, host)
    pid = p["property_id"]

    res = await client.post("/properties/update", json={"property_id": pid, "version": 1, "nightly_price": 175.5,
                                                         "amenities": ["wifi", "pool"]}, headers=host["h"])
    assert res.status_code == 200
    up = res.json()
    assert up["nightly_price"] == 175.5 and up["version"] == 2 and up["amenities"] == ["pool", "wifi"]
    ev = [e for e, _ in published if e.event_type == "property.updated"][-1]
    assert ev.payload["version"] == 2 and "nightly_price" in ev.payload["changed_fields"]

    # another host: 403 and nothing changes
    res = await client.post("/properties/update", json={"property_id": pid, "version": 2, "title": "ZTEST hacked"},
                            headers=other["h"])
    assert res.status_code == 403 and res.json()["error"]["code"] == "FORBIDDEN"
    res = await client.post("/properties/delete", json={"property_id": pid}, headers=other["h"])
    assert res.status_code == 403

    # stale version -> 409 VERSION_CONFLICT carrying the current version
    res = await client.post("/properties/update", json={"property_id": pid, "version": 1, "nightly_price": 99},
                            headers=host["h"])
    assert res.status_code == 409 and res.json()["error"]["code"] == "VERSION_CONFLICT"
    assert res.json()["error"]["details"]["current_version"] == 2

    got = await client.post("/properties/get", json={"property_id": pid}, headers=host["h"])
    assert got.json()["nightly_price"] == 175.5  # the rejected update changed nothing


async def test_update_requires_a_field_and_valid_values(client, actors, published):
    host = await actors.host()
    p = await create(client, host)
    res = await client.post("/properties/update", json={"property_id": p["property_id"], "version": 1},
                            headers=host["h"])
    assert res.status_code == 400
    res = await client.post("/properties/update", json={"property_id": p["property_id"], "version": 1,
                                                         "nightly_price": -1}, headers=host["h"])
    assert res.status_code == 400


async def test_unknown_property_is_404(client, actors):
    host = await actors.host()
    for path, extra in (("get", {}), ("update", {"version": 1, "title": "ZTEST x"}), ("delete", {})):
        res = await client.post(f"/properties/{path}", json={"property_id": str(uuid.uuid4()), **extra},
                                headers=host["h"])
        assert res.status_code == 404 and res.json()["error"]["code"] == "NOT_FOUND", path


async def test_delete_is_soft_and_hides_property(client, actors, published):
    host, guest = await actors.host(), await actors.guest()
    p = await create(client, host)
    pid = p["property_id"]
    res = await client.post("/properties/delete", json={"property_id": pid}, headers=host["h"])
    assert res.status_code == 200 and res.json() == {"deleted": True}
    assert (await client.post("/properties/get", json={"property_id": pid}, headers=host["h"])).status_code == 404
    assert (await client.post("/properties/save", json={"property_id": pid, "saved": True},
                              headers=guest["h"])).status_code == 404
    async with actors.sm() as s:  # the row is still there, status DELETED
        from sqlalchemy import text
        st = (await s.execute(text("SELECT status FROM properties WHERE property_id=:p"), {"p": pid})).scalar_one()
    assert st == "DELETED"
    assert [e.payload["property_id"] for e, _ in published if e.event_type == "property.deleted"] == [pid]


async def test_save_and_list_saved(client, actors, published):
    host, guest = await actors.host(), await actors.guest()
    p = await create(client, host)
    pid = p["property_id"]
    assert (await client.post("/properties/save", json={"property_id": pid, "saved": True},
                              headers=host["h"])).status_code == 403  # guests only
    r = await client.post("/properties/save", json={"property_id": pid, "saved": True}, headers=guest["h"])
    assert r.json() == {"saved": True}
    await client.post("/properties/save", json={"property_id": pid, "saved": True}, headers=guest["h"])  # idempotent
    res = await client.post("/properties/saved", json={"guest_id": guest["id"]}, headers=guest["h"])
    assert res.json()["total"] == 1 and res.json()["items"][0]["property_id"] == pid
    events = [e.payload["saved"] for e, _ in published if e.event_type == "property.saved"]
    assert events == [True]  # the repeat did not change anything, so no second event

    other = await actors.guest()
    res = await client.post("/properties/saved", json={"guest_id": guest["id"]}, headers=other["h"])
    assert res.status_code == 403
    await client.post("/properties/save", json={"property_id": pid, "saved": False}, headers=guest["h"])
    res = await client.post("/properties/saved", json={"guest_id": guest["id"]}, headers=guest["h"])
    assert res.json()["total"] == 0
