"""Use cases for messaging-service: open thread, list, send, mark read. Rules live here, SQL/Mongo in dal.py."""

from __future__ import annotations

from typing import Any

from app import dal, events
from stayshare_common.auth import Actor
from stayshare_common.errors import ApiError
from stayshare_common.ids import new_id
from stayshare_common.tracing import current_trace_id, trace_step


def require_key(key: str | None) -> str:
    if not key or not key.strip() or len(key) > 100:
        raise ApiError(400, "VALIDATION_ERROR", "The Idempotency-Key header is required (1 to 100 characters)")
    return key.strip()


def other_participant(thread: dict[str, Any], me: str) -> str:
    return next(p for p in thread["participant_ids"] if p != me)


async def load_thread_for(thread_id: str, actor: Actor) -> dict[str, Any]:
    thread = await dal.get_thread(thread_id)
    if thread is None:
        raise ApiError(404, "NOT_FOUND", "Thread not found", {"thread_id": thread_id})
    if actor.id not in thread["participant_ids"]:
        raise ApiError(403, "FORBIDDEN", "Only the two people in this conversation can see it")
    return thread


async def enrich(threads: list[dict[str, Any]], me: str) -> list[dict[str, Any]]:
    """Add property title, the other person's name and my unread count (read-only lookups)."""
    others = {t["thread_id"]: other_participant(t, me) for t in threads}
    people = await dal.names(sorted(set(others.values())))
    titles = await dal.property_titles(sorted({t["property_id"] for t in threads}))
    unread = await dal.unread_counts(me, [t["thread_id"] for t in threads])
    out = []
    for t in threads:
        other_id = others[t["thread_id"]]
        who = people.get(other_id) or {"role": "guest", "name": "Former user"}
        out.append(
            {
                **t,
                "property_title": titles.get(t["property_id"]),
                "unread_count": unread.get(t["thread_id"], 0),
                "other": {"user_id": other_id, "role": who["role"], "name": who["name"]},
            }
        )
    return out


async def open_thread(actor: Actor, property_id: str, other_user_id: str, reservation_id: str | None) -> dict[str, Any]:
    if other_user_id == actor.id:
        raise ApiError(
            400, "VALIDATION_ERROR", "You cannot start a conversation with yourself", {"field": "other_user_id"}
        )
    prop = await dal.property_basic(property_id)
    if prop is None or prop["status"] == "DELETED":
        raise ApiError(404, "NOT_FOUND", "Property not found", {"property_id": property_id})
    other_role = await dal.user_role(other_user_id)
    if other_role is None:
        raise ApiError(404, "NOT_FOUND", "That user does not exist", {"other_user_id": other_user_id})
    if other_role == actor.role:
        raise ApiError(422, "UNPROCESSABLE", "A conversation is between one guest and one host")
    host_id = actor.id if actor.role == "host" else other_user_id
    if host_id != prop["host_id"]:
        raise ApiError(
            422,
            "UNPROCESSABLE",
            "The host in this conversation must be the host of the property",
            {"property_id": property_id},
        )
    if reservation_id:
        res = await dal.reservation_parties(reservation_id)
        guest_id = other_user_id if actor.role == "host" else actor.id
        if res is None or res["property_id"] != property_id or res["guest_id"] != guest_id or res["host_id"] != host_id:
            raise ApiError(
                422,
                "UNPROCESSABLE",
                "That reservation is not between these two people for this property",
                {"reservation_id": reservation_id},
            )
    thread = await dal.open_thread(property_id, actor.id, other_user_id, reservation_id)
    return (await enrich([thread], actor.id))[0]


async def get_thread(actor: Actor, thread_id: str) -> dict[str, Any]:
    thread = await load_thread_for(thread_id, actor)
    return (await enrich([thread], actor.id))[0]


async def threads_by_user(actor: Actor, user_id: str, limit: int) -> list[dict[str, Any]]:
    if user_id != actor.id:
        raise ApiError(403, "FORBIDDEN", "You can only list your own conversations")
    return await enrich(await dal.threads_by_user(user_id, limit), user_id)


async def list_messages(actor: Actor, thread_id: str, before, limit: int) -> dict[str, Any]:
    await load_thread_for(thread_id, actor)
    items, has_more = await dal.list_messages(thread_id, before, limit)
    return {"items": items, "has_more": has_more}


async def send(actor: Actor, thread_id: str, message_text: str, key: str | None) -> dict[str, Any]:
    key = require_key(key)
    text = message_text.strip()
    if not text:
        raise ApiError(400, "VALIDATION_ERROR", "message_text must not be blank", {"field": "message_text"})
    thread = await load_thread_for(thread_id, actor)
    trace_id = current_trace_id() or new_id()
    # the sender is part of the stored key, so nobody can collide with (or read) another user's retry
    msg, created = await dal.insert_message(
        thread, actor.id, other_participant(thread, actor.id), text, f"{actor.id}:{key}", trace_id
    )
    if not created and (msg["thread_id"] != thread_id or msg["message_text"] != text):
        raise ApiError(409, "DUPLICATE_REQUEST", "Idempotency-Key was already used with a different message")
    # Publish on EVERY call (also a replay): if the first call stored the message and then lost its event, the
    # client's retry repairs that. Consumers drop the repeat via the event's idempotency_key.
    try:
        await events.publish(events.message_sent_event(msg, actor.actor_id), key=thread_id)
    except Exception as e:  # noqa: BLE001
        await trace_step("publish message.sent", "ERROR", error=str(e), trace_id=msg["trace_id"])
        raise ApiError(
            503,
            "SERVICE_UNAVAILABLE",
            "The message was saved but could not be announced yet; retry with the same Idempotency-Key",
            {"message_id": msg["message_id"]},
        ) from e
    await trace_step(
        "send message", "OK", trace_id=msg["trace_id"], details={"message_id": msg["message_id"], "replay": not created}
    )
    return msg


async def mark_read(actor: Actor, thread_id: str, up_to_message_id: str) -> int:
    await load_thread_for(thread_id, actor)
    n = await dal.mark_read(thread_id, actor.id, up_to_message_id)
    if n is None:
        raise ApiError(404, "NOT_FOUND", "Message not found in this thread", {"message_id": up_to_message_id})
    return n
