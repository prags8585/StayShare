"""messaging-service API: threads (idempotent open, participants only), messages (idempotent send, paging, read)."""

import asyncio
import uuid

from stayshare_common.db import get_mongo_db


async def open_thread(client, w, who=None, guest=0, **extra):
    headers = who or w.guest(guest)
    other = w.host_id if who is None else w.guests[guest]
    r = await client.post(
        "/threads/open", headers=headers, json={"property_id": w.property_id, "other_user_id": other, **extra}
    )
    assert r.status_code == 200, r.text
    return r.json()


async def send(client, headers, thread_id, text="hello", key=None):
    return await client.post(
        "/messages/send",
        headers={**headers, "Idempotency-Key": key or uuid.uuid4().hex},
        json={"thread_id": thread_id, "message_text": text},
    )


# ----------------------------------------------------------------------------- threads
async def test_open_is_idempotent_by_pair_and_property(client, world):
    a = await open_thread(client, world)
    b = await open_thread(client, world)
    # the host opening it from the other side lands in the SAME thread
    c = await open_thread(client, world, who=world.host, guest=0)
    assert a["thread_id"] == b["thread_id"] == c["thread_id"]
    assert sorted(a["participant_ids"]) == sorted([world.host_id, world.guests[0]])
    assert a["pair_key"].endswith(world.property_id)
    assert a["other"]["role"] == "host" and a["property_title"]
    assert await get_mongo_db().message_threads.count_documents({"pair_key": a["pair_key"]}) == 1


async def test_concurrent_opens_create_one_thread(client, world):
    results = await asyncio.gather(*[open_thread(client, world, guest=1) for _ in range(8)])
    assert len({r["thread_id"] for r in results}) == 1


async def test_open_rules(client, world):
    # yourself
    r = await client.post(
        "/threads/open",
        headers=world.guest(0),
        json={"property_id": world.property_id, "other_user_id": world.guests[0]},
    )
    assert r.status_code == 400
    # guest with guest
    r = await client.post(
        "/threads/open",
        headers=world.guest(0),
        json={"property_id": world.property_id, "other_user_id": world.guests[1]},
    )
    assert r.status_code == 422
    # a host who is not the property's host
    r = await client.post(
        "/threads/open",
        headers=world.guest(0),
        json={"property_id": world.property_id, "other_user_id": str(uuid.uuid4())},
    )
    assert r.status_code == 404
    # unknown property
    r = await client.post(
        "/threads/open", headers=world.guest(0), json={"property_id": str(uuid.uuid4()), "other_user_id": world.host_id}
    )
    assert r.status_code == 404
    # a reservation that is not theirs
    r = await client.post(
        "/threads/open",
        headers=world.guest(0),
        json={"property_id": world.property_id, "other_user_id": world.host_id, "reservation_id": str(uuid.uuid4())},
    )
    assert r.status_code == 422
    # no token
    assert (await client.post("/threads/open", json={})).status_code == 401


async def test_only_participants_can_read(client, world):
    t = await open_thread(client, world, guest=0)
    await send(client, world.guest(0), t["thread_id"], "private")
    for who in (world.guest(1), world.guest(2)):
        assert (await client.post("/threads/get", headers=who, json={"thread_id": t["thread_id"]})).status_code == 403
        assert (await client.post("/messages/list", headers=who, json={"thread_id": t["thread_id"]})).status_code == 403
        assert (await send(client, who, t["thread_id"], "intruder")).status_code == 403
    assert (
        await client.post("/threads/get", headers=world.host, json={"thread_id": t["thread_id"]})
    ).status_code == 200
    assert (
        await client.post("/threads/get", headers=world.guest(0), json={"thread_id": str(uuid.uuid4())})
    ).status_code == 404


async def test_by_user_newest_first_and_self_only(client, world):
    t0 = await open_thread(client, world, guest=0)
    t1 = await open_thread(client, world, guest=1)
    await send(client, world.guest(0), t0["thread_id"], "first")
    await asyncio.sleep(0.01)
    await send(client, world.guest(1), t1["thread_id"], "second")
    r = await client.post("/threads/byUser", headers=world.host, json={"user_id": world.host_id})
    ids = [t["thread_id"] for t in r.json()["items"]]
    assert ids.index(t1["thread_id"]) < ids.index(t0["thread_id"])
    row = next(t for t in r.json()["items"] if t["thread_id"] == t1["thread_id"])
    assert row["last_message_preview"] == "second" and row["unread_count"] == 1
    assert row["other"]["user_id"] == world.guests[1]
    # somebody else's inbox
    r = await client.post("/threads/byUser", headers=world.guest(0), json={"user_id": world.host_id})
    assert r.status_code == 403


# ----------------------------------------------------------------------------- messages
async def test_send_stores_publishes_and_updates_thread(client, world, published):
    t = await open_thread(client, world)
    r = await send(client, world.guest(0), t["thread_id"], "  Is the flat free in March?  ")
    assert r.status_code == 201
    m = r.json()
    assert m["message_text"] == "Is the flat free in March?"
    assert m["sender_id"] == world.guests[0] and m["receiver_id"] == world.host_id and m["delivery_status"] == "SENT"
    env, key = published[-1]
    assert env.event_type == "message.sent" and key == t["thread_id"]
    assert env.payload["message_id"] == m["message_id"] and env.payload["receiver_id"] == world.host_id
    assert env.payload["preview"] == "Is the flat free in March?"
    th = (await client.post("/threads/get", headers=world.guest(0), json={"thread_id": t["thread_id"]})).json()
    assert th["last_message_preview"] == "Is the flat free in March?" and th["last_message_at"]


async def test_preview_is_at_most_100_chars(client, world, published):
    t = await open_thread(client, world)
    await send(client, world.guest(0), t["thread_id"], "x" * 500)
    assert len(published[-1][0].payload["preview"]) == 100


async def test_send_is_idempotent(client, world, published):
    t = await open_thread(client, world)
    key = uuid.uuid4().hex
    a = await send(client, world.guest(0), t["thread_id"], "once", key)
    b = await send(client, world.guest(0), t["thread_id"], "once", key)
    assert a.status_code == b.status_code == 201
    assert a.json()["message_id"] == b.json()["message_id"]
    msgs = (await client.post("/messages/list", headers=world.guest(0), json={"thread_id": t["thread_id"]})).json()
    assert len(msgs["items"]) == 1
    # the replay re-publishes the SAME event (same idempotency key) so consumers can drop the repeat
    assert len(published) == 2
    assert published[0][0].idempotency_key == published[1][0].idempotency_key
    # same key, different text
    c = await send(client, world.guest(0), t["thread_id"], "something else", key)
    assert c.status_code == 409 and c.json()["error"]["code"] == "DUPLICATE_REQUEST"


async def test_concurrent_sends_with_one_key_store_one_message(client, world):
    t = await open_thread(client, world)
    key = uuid.uuid4().hex
    rs = await asyncio.gather(*[send(client, world.guest(0), t["thread_id"], "double click", key) for _ in range(10)])
    assert {r.status_code for r in rs} == {201}
    assert len({r.json()["message_id"] for r in rs}) == 1
    assert await get_mongo_db().messages.count_documents({"thread_id": t["thread_id"]}) == 1


async def test_same_key_from_two_users_is_two_messages(client, world):
    t = await open_thread(client, world)
    key = uuid.uuid4().hex
    a = await send(client, world.guest(0), t["thread_id"], "from guest", key)
    b = await send(client, world.host, t["thread_id"], "from host", key)
    assert a.status_code == b.status_code == 201 and a.json()["message_id"] != b.json()["message_id"]


async def test_key_and_text_validation(client, world):
    t = await open_thread(client, world)
    h = world.guest(0)
    r = await client.post("/messages/send", headers=h, json={"thread_id": t["thread_id"], "message_text": "hi"})
    assert r.status_code == 400  # no Idempotency-Key
    assert (await send(client, h, t["thread_id"], "")).status_code == 400
    assert (await send(client, h, t["thread_id"], "   ")).status_code == 400
    assert (await send(client, h, t["thread_id"], "x" * 2001)).status_code == 400
    assert (await send(client, h, t["thread_id"], "x" * 2000)).status_code == 201


async def test_publish_failure_is_503_and_retry_repairs(client, world, published):
    t = await open_thread(client, world)
    key = uuid.uuid4().hex
    published.fail["on"] = True
    r = await send(client, world.guest(0), t["thread_id"], "kafka is down", key)
    assert r.status_code == 503
    published.fail["on"] = False
    r2 = await send(client, world.guest(0), t["thread_id"], "kafka is down", key)
    assert r2.status_code == 201
    assert r2.json()["message_id"] == r.json()["error"]["details"]["message_id"]  # same stored message, now announced
    assert len(published) == 1
    assert await get_mongo_db().messages.count_documents({"thread_id": t["thread_id"]}) == 1


async def test_list_pages_oldest_first(client, world):
    t = await open_thread(client, world)
    for i in range(7):
        await send(client, world.guest(0) if i % 2 == 0 else world.host, t["thread_id"], f"m{i}")
        await asyncio.sleep(0.003)
    page = (
        await client.post("/messages/list", headers=world.host, json={"thread_id": t["thread_id"], "limit": 3})
    ).json()
    assert [m["message_text"] for m in page["items"]] == ["m4", "m5", "m6"] and page["has_more"] is True
    older = (
        await client.post(
            "/messages/list",
            headers=world.host,
            json={"thread_id": t["thread_id"], "limit": 50, "before": page["items"][0]["timestamp"]},
        )
    ).json()
    assert [m["message_text"] for m in older["items"]] == ["m0", "m1", "m2", "m3"] and older["has_more"] is False
    assert (
        await client.post("/messages/list", headers=world.host, json={"thread_id": t["thread_id"], "limit": 51})
    ).status_code == 400


async def test_mark_read(client, world):
    t = await open_thread(client, world)
    ids = []
    for i in range(3):
        ids.append((await send(client, world.guest(0), t["thread_id"], f"m{i}")).json()["message_id"])
        await asyncio.sleep(0.003)
    # the sender cannot "read" their own messages
    r = await client.post(
        "/messages/markRead", headers=world.guest(0), json={"thread_id": t["thread_id"], "up_to_message_id": ids[2]}
    )
    assert r.json() == {"updated": 0}
    r = await client.post(
        "/messages/markRead", headers=world.host, json={"thread_id": t["thread_id"], "up_to_message_id": ids[1]}
    )
    assert r.json() == {"updated": 2}
    th = (await client.post("/threads/byUser", headers=world.host, json={"user_id": world.host_id})).json()["items"]
    assert next(x for x in th if x["thread_id"] == t["thread_id"])["unread_count"] == 1
    # repeating changes nothing
    r = await client.post(
        "/messages/markRead", headers=world.host, json={"thread_id": t["thread_id"], "up_to_message_id": ids[1]}
    )
    assert r.json() == {"updated": 0}
    r = await client.post(
        "/messages/markRead",
        headers=world.host,
        json={"thread_id": t["thread_id"], "up_to_message_id": str(uuid.uuid4())},
    )
    assert r.status_code == 404
