"""Publish a sample event (or a deliberately malformed one) to Kafka. Used by `make event` / `make bad-event`.

    python scripts/publish_event.py --topic booking.pending [--file path.json] [--trace-id ID] [--count N]
    python scripts/publish_event.py --topic property.viewed --bad
Prints one JSON line per message: topic, partition, offset, event_id, trace_id.
"""

import argparse
import asyncio
import json
from pathlib import Path

from stayshare_common.envelope import make_event
from stayshare_common.ids import new_id
from stayshare_common.kafka import EventProducer

SAMPLES = Path(__file__).parent / "samples"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", required=True)
    ap.add_argument("--file")
    ap.add_argument("--trace-id")
    ap.add_argument("--count", type=int, default=1)
    ap.add_argument("--bad", action="store_true", help="send an invalid envelope (should land in dlq.events)")
    a = ap.parse_args()

    async with EventProducer() as producer:
        for _ in range(a.count):
            if a.bad:
                trace = a.trace_id or new_id()
                raw = json.dumps({"event_type": a.topic, "trace_id": trace, "payload": "not-an-object"}).encode()
                md = await producer.publish_raw(a.topic, raw, key="bad-event")
                print(json.dumps({"topic": a.topic, "partition": md.partition, "offset": md.offset,
                                  "malformed": True, "trace_id": trace}))
                continue
            sample = json.loads(Path(a.file or SAMPLES / f"{a.topic}.json").read_text())
            env = make_event(a.topic, sample["entity_type"], sample["entity_id"], sample["payload"],
                             sample["actor_id"], trace_id=a.trace_id)
            md = await producer.publish(env)
            print(json.dumps({"topic": a.topic, "partition": md.partition, "offset": md.offset,
                              "event_id": env.event_id, "trace_id": env.trace_id}))


if __name__ == "__main__":
    asyncio.run(main())
