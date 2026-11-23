"""/properties/availability (PDF 13.3). Phase 2 DoD:

  * two concurrent updates on the same block: exactly one succeeds, the other gets 409 VERSION_CONFLICT
  * blocking dates that overlap a CONFIRMED reservation -> 409 DATE_CONFLICT
"""

import asyncio

from sqlalchemy import text

from stayshare_common.ids import new_id
from tests.conftest import make_body

AV = "/properties/availability"


async def mk(client, host):
    res = await client.post("/properties/create", json=make_body(), headers=host["h"])
    assert res.status_code == 201
    return res.json()["property_id"]


async def block(client, host, pid, start, end, note=None):
    return await client.post(AV, json={"property_id": pid, "action": "block", "start_date": start,
                                       "end_date": end, "note": note}, headers=host["h"])


async def test_block_get_update_unblock(client, actors, published):
    host = await actors.host()
    pid = await mk(client, host)
    res = await block(client, host, pid, "2034-03-10", "2034-03-14", "maintenance")
    assert res.status_code == 200
    b = res.json()["block"]
    assert b["status"] == "BLOCKED" and b["version"] == 1 and b["note"] == "maintenance"
    assert {"check_in": "2034-03-10", "check_out": "2034-03-14", "source": "block"} in res.json()["taken_ranges"]
    ev = [e for e, _ in published if e.event_type == "availability.updated"][-1]
    assert ev.payload["status"] == "BLOCKED" and ev.payload["start_date"] == "2034-03-10"

    res = await client.post(AV, json={"property_id": pid, "action": "update", "availability_id": b["availability_id"],
                                      "version": 1, "end_date": "2034-03-16"}, headers=host["h"])
    assert res.status_code == 200 and res.json()["block"]["version"] == 2
    assert res.json()["block"]["end_date"] == "2034-03-16" and res.json()["block"]["note"] == "maintenance"

    res = await client.post(AV, json={"property_id": pid, "action": "unblock", "availability_id": b["availability_id"],
                                      "version": 2}, headers=host["h"])
    assert res.status_code == 200 and res.json()["block"]["status"] == "AVAILABLE"
    assert res.json()["taken_ranges"] == []  # no longer taken
    ev = [e for e, _ in published if e.event_type == "availability.updated"][-1]
    assert ev.payload["status"] == "AVAILABLE" and ev.payload["version"] == 3


async def test_guest_sees_taken_ranges_but_not_notes(client, actors):
    host, guest = await actors.host(), await actors.guest()
    pid = await mk(client, host)
    await block(client, host, pid, "2034-04-01", "2034-04-03", "private: family visit")
    res = await client.post(AV, json={"property_id": pid, "action": "get"}, headers=guest["h"])
    assert res.status_code == 200
    assert res.json()["taken_ranges"] == [{"check_in": "2034-04-01", "check_out": "2034-04-03", "source": "block"}]
    assert all(b["note"] is None for b in res.json()["blocks"])
    own = await client.post(AV, json={"property_id": pid, "action": "get"}, headers=host["h"])
    assert own.json()["blocks"][0]["note"] == "private: family visit"


async def test_only_the_owner_host_can_change_availability(client, actors, published):
    host, other, guest = await actors.host(), await actors.host(), await actors.guest()
    pid = await mk(client, host)
    assert (await block(client, other, pid, "2034-05-01", "2034-05-03")).status_code == 403
    assert (await block(client, guest, pid, "2034-05-01", "2034-05-03")).status_code == 403
    res = await client.post(AV, json={"property_id": new_id(), "action": "get"}, headers=host["h"])
    assert res.status_code == 404
    assert not [e for e, _ in published if e.event_type == "availability.updated"]


async def test_validation(client, actors):
    host = await actors.host()
    pid = await mk(client, host)
    for body in ({"action": "block"}, {"action": "block", "start_date": "2034-05-05", "end_date": "2034-05-05"},
                 {"action": "block", "start_date": "2034-05-05", "end_date": "2034-05-01"},
                 {"action": "unblock"}, {"action": "update", "availability_id": new_id()}, {"action": "explode"}):
        res = await client.post(AV, json={"property_id": pid, **body}, headers=host["h"])
        assert res.status_code == 400 and res.json()["error"]["code"] == "VALIDATION_ERROR", body


# ----------------------------------------------------------------------------- DoD: DATE_CONFLICT
async def test_block_over_confirmed_reservation_is_date_conflict(client, actors, published):
    host, guest = await actors.host(), await actors.guest()
    pid = await mk(client, host)
    await actors.reservation(pid, host["id"], guest["id"], "2034-06-10", "2034-06-15", "CONFIRMED")

    for start, end in (("2034-06-12", "2034-06-13"),  # inside
                       ("2034-06-08", "2034-06-11"),  # overlaps the start
                       ("2034-06-14", "2034-06-20"),  # overlaps the end
                       ("2034-06-01", "2034-06-30")):  # swallows it
        res = await block(client, host, pid, start, end)
        assert res.status_code == 409 and res.json()["error"]["code"] == "DATE_CONFLICT", (start, end)
    # check_out is exclusive: blocking the night the guest leaves, or the night before they arrive, is fine
    assert (await block(client, host, pid, "2034-06-15", "2034-06-17")).status_code == 200
    assert (await block(client, host, pid, "2034-06-08", "2034-06-10")).status_code == 200


async def test_block_over_pending_reservation_and_over_other_block(client, actors):
    host, guest = await actors.host(), await actors.guest()
    pid = await mk(client, host)
    await actors.reservation(pid, host["id"], guest["id"], "2034-07-01", "2034-07-04", "PENDING")
    assert (await block(client, host, pid, "2034-07-02", "2034-07-03")).status_code == 409
    # cancelled / rejected reservations do not hold dates
    await actors.reservation(pid, host["id"], guest["id"], "2034-07-10", "2034-07-12", "CANCELLED")
    assert (await block(client, host, pid, "2034-07-10", "2034-07-12")).status_code == 200
    assert (await block(client, host, pid, "2034-07-11", "2034-07-13")).status_code == 409  # overlaps our own block


async def test_update_cannot_extend_a_block_over_a_reservation(client, actors):
    host, guest = await actors.host(), await actors.guest()
    pid = await mk(client, host)
    await actors.reservation(pid, host["id"], guest["id"], "2034-08-10", "2034-08-12", "CONFIRMED")
    b = (await block(client, host, pid, "2034-08-05", "2034-08-08")).json()["block"]
    res = await client.post(AV, json={"property_id": pid, "action": "update", "availability_id": b["availability_id"],
                                      "version": 1, "end_date": "2034-08-11"}, headers=host["h"])
    assert res.status_code == 409 and res.json()["error"]["code"] == "DATE_CONFLICT"


# ----------------------------------------------------------------------------- DoD: VERSION_CONFLICT
async def test_stale_version_is_conflict(client, actors):
    host = await actors.host()
    pid = await mk(client, host)
    b = (await block(client, host, pid, "2034-09-01", "2034-09-03")).json()["block"]
    ok = await client.post(AV, json={"property_id": pid, "action": "update", "availability_id": b["availability_id"],
                                     "version": 1, "note": "v2"}, headers=host["h"])
    assert ok.status_code == 200
    stale = await client.post(AV, json={"property_id": pid, "action": "update",
                                        "availability_id": b["availability_id"], "version": 1, "note": "late"},
                              headers=host["h"])
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "VERSION_CONFLICT"
    assert stale.json()["error"]["details"]["current_version"] == 2


async def test_two_concurrent_updates_exactly_one_wins(client, actors):
    """Both requests carry version 1. The property row lock serialises them; the loser sees version 2."""
    for _ in range(5):  # repeat: a race that passes once proves little
        host = await actors.host()
        pid = await mk(client, host)
        b = (await block(client, host, pid, "2034-10-01", "2034-10-05")).json()["block"]

        def upd(note, pid=pid, b=b, host=host):
            return client.post(AV, json={"property_id": pid, "action": "update",
                                         "availability_id": b["availability_id"], "version": 1, "note": note},
                               headers=host["h"])

        r1, r2 = await asyncio.gather(upd("first"), upd("second"))
        codes = sorted([r1.status_code, r2.status_code])
        assert codes == [200, 409], (r1.text, r2.text)
        loser = r1 if r1.status_code == 409 else r2
        assert loser.json()["error"]["code"] == "VERSION_CONFLICT"
        async with actors.sm() as s:
            row = (await s.execute(text("SELECT version, note FROM availability_blocks WHERE availability_id=:a"),
                                   {"a": b["availability_id"]})).one()
        assert row[0] == 2  # exactly one increment
        winner = r1 if r1.status_code == 200 else r2
        assert row[1] == winner.json()["block"]["note"]  # the stored note is the winner's, not a mix


async def test_ten_concurrent_updates_one_winner(client, actors):
    host = await actors.host()
    pid = await mk(client, host)
    b = (await block(client, host, pid, "2034-11-01", "2034-11-05")).json()["block"]
    rs = await asyncio.gather(*[client.post(AV, json={"property_id": pid, "action": "update",
                                                       "availability_id": b["availability_id"], "version": 1,
                                                       "note": f"n{i}"}, headers=host["h"]) for i in range(10)])
    assert sorted(r.status_code for r in rs) == [200] + [409] * 9


# ----------------------------------------------------------------------------- shared lock with the booking worker
async def test_availability_waits_for_the_property_row_lock(client, actors):
    """The booking worker takes SELECT ... FROM properties FOR UPDATE and then inserts a reservation. A host
    block for the same property must wait for that transaction, then see the new reservation (DATE_CONFLICT)."""
    host, guest = await actors.host(), await actors.guest()
    pid = await mk(client, host)

    async with actors.sm() as worker:
        await worker.begin()
        await worker.execute(text("SELECT property_id FROM properties WHERE property_id=:p FOR UPDATE"), {"p": pid})
        blocked = asyncio.create_task(block(client, host, pid, "2034-12-10", "2034-12-12"))
        await asyncio.sleep(1.0)
        assert not blocked.done(), "availability write did not wait for the property row lock"

        await worker.execute(text(
            "INSERT INTO reservations (reservation_id, property_id, guest_id, host_id, check_in, check_out, "
            "guest_count, nightly_price, cleaning_fee, total_price, price_breakdown, status, idempotency_key, "
            "trace_id) VALUES (:r, :p, :g, :h, '2034-12-11', '2034-12-13', 2, 100, 0, 200, '{}', 'PENDING', :k, :t)"),
            {"r": new_id(), "p": pid, "g": guest["id"], "h": host["id"], "k": f"ztest-{new_id()}", "t": new_id()})
        await worker.commit()

    res = await asyncio.wait_for(blocked, 10)
    assert res.status_code == 409 and res.json()["error"]["code"] == "DATE_CONFLICT"
