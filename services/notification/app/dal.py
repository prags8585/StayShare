"""Data access for notification-service. The service owns no data; it only READS who is in a chat thread so a
client cannot subscribe to a conversation it is not part of (Mongo `message_threads`)."""

from __future__ import annotations

from stayshare_common.db import get_mongo_db


async def thread_participants(thread_id: str) -> list[str] | None:
    doc = await get_mongo_db().message_threads.find_one({"thread_id": thread_id}, {"participant_ids": 1})
    return list(doc["participant_ids"]) if doc else None
