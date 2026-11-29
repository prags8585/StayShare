"""notification-service over a REAL WebSocket (uvicorn in the test's event loop + the `websockets` client)."""

import asyncio
import json
import uuid

import pytest
import websockets
from websockets.exceptions import ConnectionClosed

from app.service import hub
from tests.conftest import booking_event, message_event, token


async def connect(server, role="guest", uid=None):
    uid = uid or str(uuid.uuid4())
    ws = await websockets.connect(f"{server}/ws?token={token(role, uid)}")
    hello = json.loads(await ws.recv())
    assert hello["type"] == "connected" and hello["subscription"] == f"user:{uid}"
    return ws, uid


async def recv(ws, timeout=3):
    return json.loads(await asyncio.wait_for(ws.recv(), timeout))


async def ask(ws, **msg):
    await ws.send(json.dumps(msg))
    return await recv(ws)


async def wait_for(cond, timeout=3):
    for _ in range(int(timeout / 0.02)):
        if cond():
            return True
        await asyncio.sleep(0.02)
    return cond()


# ----------------------------------------------------------------------------- authentication
@pytest.mark.parametrize("query", ["", "?token=", "?token=not-a-jwt"])
async def test_bad_token_is_closed_with_4401(server, query):
    ws = await websockets.connect(f"{server}/ws{query}")
    with pytest.raises(ConnectionClosed) as e:
        await ws.recv()
    assert e.value.rcvd.code == 4401
    assert hub.connection_count() == 0


async def test_expired_or_forged_token_is_rejected(server):
    import jwt

    forged = jwt.encode({"sub": "guest:abc", "role": "guest", "exp": 9999999999}, "wrong-secret", algorithm="HS256")
    ws = await websockets.connect(f"{server}/ws?token={forged}")
    with pytest.raises(ConnectionClosed) as e:
        await ws.recv()
    assert e.value.rcvd.code == 4401


# ----------------------------------------------------------------------------- push
async def test_user_channel_is_automatic_and_booking_push_arrives(server):
    guest, g = await connect(server, "guest")
    host, h = await connect(server, "host")
    prop = str(uuid.uuid4())
    await hub.dispatch(booking_event("pending", g, h, prop))
    pg, ph = await recv(guest), await recv(host)
    assert pg["channel"] == f"user:{g}" and ph["channel"] == f"user:{h}"
    assert pg["event_type"] == "booking.pending" and pg["payload"]["total_price"] == 500.0
    assert pg["trace_id"] and pg["event_timestamp"].endswith("Z") and pg["sent_at"].endswith("Z")
    await guest.close()
    await host.close()


async def test_two_browsers_on_one_property_both_see_the_dates(server):
    """PDF 13.4: guest 2 books, guest 1 (only watching the property) is told which dates went."""
    watcher, _ = await connect(server, "guest")
    booker, b = await connect(server, "guest")
    host_id, prop = str(uuid.uuid4()), str(uuid.uuid4())
    assert (await ask(watcher, action="subscribe", channel=f"property:{prop}"))["type"] == "subscribed"
    await hub.dispatch(booking_event("pending", b, host_id, prop))
    push = await recv(watcher)
    assert push["channel"] == f"property:{prop}" and push["event_type"] == "booking.pending"
    assert push["payload"]["check_in"] == "2027-03-01" and push["payload"]["check_out"] == "2027-03-04"
    assert "guest_id" not in push["payload"] and "total_price" not in push["payload"]  # privacy
    assert (await recv(booker))["channel"] == f"user:{b}"
    # unsubscribe stops it
    assert (await ask(watcher, action="unsubscribe", channel=f"property:{prop}"))["type"] == "unsubscribed"
    await hub.dispatch(booking_event("approved", b, host_id, prop))
    with pytest.raises(TimeoutError):
        await recv(watcher, timeout=0.3)
    await watcher.close()
    await booker.close()


# ----------------------------------------------------------------------------- authorisation of channels
async def test_cannot_listen_to_somebody_elses_user_channel(server):
    ws, _ = await connect(server)
    r = await ask(ws, action="subscribe", channel=f"user:{uuid.uuid4()}")
    assert r["type"] == "error" and r["code"] == "FORBIDDEN"
    await ws.close()


@pytest.mark.parametrize("role", ["guest", "host"])
async def test_browser_style_user_channel_gets_personal_pushes(server, role):
    """The frontend subscribes to user:<JWT sub> = user:guest:<uuid>; personal events must reach that name too."""
    ws, uid = await connect(server, role)
    me = f"user:{role}:{uid}"
    assert (await ask(ws, action="subscribe", channel=me))["type"] == "subscribed"
    guest, host = (uid, str(uuid.uuid4())) if role == "guest" else (str(uuid.uuid4()), uid)
    await hub.dispatch(booking_event("approved", guest, host, str(uuid.uuid4())))
    got = sorted([(await recv(ws))["channel"], (await recv(ws))["channel"]])
    assert got == sorted([f"user:{uid}", me])
    with pytest.raises(TimeoutError):  # exactly one push per name, never the other role's alias
        await recv(ws, timeout=0.3)
    await ws.close()


@pytest.mark.parametrize("channel", ["user:guest:{other}", "user:host:{other}", "user:admin:{me}", "user:x:y:{me}"])
async def test_cannot_use_an_alias_for_somebody_else(server, channel):
    ws, uid = await connect(server)
    r = await ask(ws, action="subscribe", channel=channel.format(other=uuid.uuid4(), me=uid))
    assert r["type"] == "error" and r["code"] == "FORBIDDEN"
    await ws.close()


async def test_thread_channel_is_for_participants_only(server, mongo):
    from stayshare_common.db import get_mongo_db

    a, b, outsider, tid = (str(uuid.uuid4()) for _ in range(4))
    await get_mongo_db().message_threads.insert_one(
        {"thread_id": tid, "participant_ids": sorted([a, b]), "property_id": "p", "pair_key": "ztest-" + tid}
    )
    mongo.append(tid)
    wa, _ = await connect(server, "guest", a)
    wo, _ = await connect(server, "guest", outsider)
    assert (await ask(wa, action="subscribe", channel=f"thread:{tid}"))["type"] == "subscribed"
    denied = await ask(wo, action="subscribe", channel=f"thread:{tid}")
    assert denied["type"] == "error" and denied["code"] == "FORBIDDEN"
    assert (await ask(wo, action="subscribe", channel=f"thread:{uuid.uuid4()}"))[
        "code"
    ] == "FORBIDDEN"  # unknown thread
    # a message in the thread reaches the participant on the thread AND personal channel, and never the outsider
    await hub.dispatch(message_event(tid, b, a, "hello a"))
    got = {(await recv(wa))["channel"], (await recv(wa))["channel"]}
    assert got == {f"thread:{tid}", f"user:{a}"}
    with pytest.raises(TimeoutError):
        await recv(wo, timeout=0.3)
    await wa.close()
    await wo.close()


async def test_protocol_errors_do_not_kill_the_connection(server):
    ws, _ = await connect(server)
    await ws.send("this is not json")
    assert (await recv(ws))["code"] == "VALIDATION_ERROR"
    assert (await ask(ws, action="dance"))["code"] == "VALIDATION_ERROR"
    assert (await ask(ws, action="subscribe", channel="nonsense"))["code"] == "VALIDATION_ERROR"
    assert (await ask(ws, action="subscribe", channel="booking:1"))["code"] == "VALIDATION_ERROR"
    assert (await ask(ws, action="ping"))["type"] == "pong"
    await ws.close()


# ----------------------------------------------------------------------------- disconnect and reconnect
async def test_disconnect_cleans_the_registry_and_reconnect_resubscribes(server):
    ws, uid = await connect(server)
    prop = str(uuid.uuid4())
    await ask(ws, action="subscribe", channel=f"property:{prop}")
    assert hub.subscribers(f"property:{prop}") == 1
    await ws.close()
    assert await wait_for(lambda: hub.connection_count() == 0 and hub.channel_count() == 0)

    # the network dropped: a new connection knows nothing until the client subscribes again (ws.ts does that)
    await hub.dispatch(booking_event("pending", uuid.uuid4().hex and str(uuid.uuid4()), str(uuid.uuid4()), prop))
    ws2, _ = await connect(server, "guest", uid)
    assert hub.subscribers(f"property:{prop}") == 0
    await ask(ws2, action="subscribe", channel=f"property:{prop}")
    await hub.dispatch(booking_event("pending", str(uuid.uuid4()), str(uuid.uuid4()), prop))
    assert (await recv(ws2))["channel"] == f"property:{prop}"
    await ws2.close()


async def test_abruptly_dropped_client_does_not_break_pushes_to_others(server):
    flaky, _ = await connect(server)
    steady, s = await connect(server)
    prop, host = str(uuid.uuid4()), str(uuid.uuid4())
    for ws in (flaky, steady):
        await ask(ws, action="subscribe", channel=f"property:{prop}")
    flaky.transport.abort()  # no close handshake
    for _ in range(3):
        await hub.dispatch(booking_event("pending", s, host, prop))
    pushes = [await recv(steady) for _ in range(6)]  # 3 x (user + property)
    assert len(pushes) == 6
    assert await wait_for(lambda: hub.connection_count() == 1)
    await steady.close()


async def test_stats_endpoint(server):
    import httpx

    ws, _ = await connect(server)
    await hub.dispatch(booking_event("pending", str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())))
    async with httpx.AsyncClient() as c:
        r = await c.get(server.replace("ws://", "http://") + "/ws/stats")
    assert r.status_code == 200 and r.json()["connections"] == 1 and r.json()["connections_total"] == 1
    await ws.close()
