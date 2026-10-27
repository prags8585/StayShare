"""analytics-worker (owner A): stores every Kafka event in Mongo `event_log` (main.md Phase 6).

Run: python -m app.worker
"""

import asyncio

from pymongo.errors import DuplicateKeyError

from stayshare_common.db import get_mongo_db
from stayshare_common.envelope import Envelope
from stayshare_common.kafka import current_record, run_consumer
from stayshare_common.log import setup_logging
from stayshare_common.timeutil import utcnow
from stayshare_common.topics import Topics

GROUP = "analytics-worker"


async def store_event(env: Envelope) -> str:
    rec = current_record() or {}
    doc = env.model_dump(mode="python")
    doc.update(topic=rec.get("topic", env.event_type), partition=rec.get("partition"), offset=rec.get("offset"),
               received_at=utcnow())
    try:
        await get_mongo_db().event_log.insert_one(doc)
    except DuplicateKeyError:  # unique event_id: a redelivery is a no-op
        return "DUPLICATE"
    return "STORED"


async def main() -> None:
    setup_logging(GROUP)
    await run_consumer(Topics.ALL, GROUP, store_event)


if __name__ == "__main__":
    asyncio.run(main())
