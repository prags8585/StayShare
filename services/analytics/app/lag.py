"""Consumer lag per group and partition (main.md Phase 6): lag = end offset - committed offset.

Uses the aiokafka admin client. A group is `active` when its state is Stable (it has live members); groups left
behind by old containers (notification-service-<old hostname>, ai-service-stream-<old hostname>) are Empty and are
listed separately, so a dead group's old offsets are not mistaken for a backlog.

aiokafka 0.12 cannot decode Kafka 3.8's DescribeGroups reply for some empty groups ("buffer underrun", and the
connection is closed), so groups are described one at a time and an undecodable one is reported as state UNKNOWN.
Results are cached for 5 s.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from aiokafka import AIOKafkaConsumer
from aiokafka.admin import AIOKafkaAdminClient

from stayshare_common.config import get_settings

log = logging.getLogger("analytics.lag")
_cache: tuple[float, list[dict[str, Any]]] | None = None
TTL_S = 5.0


async def _describe(bootstrap: str, group: str) -> tuple[str, int]:
    admin = AIOKafkaAdminClient(bootstrap_servers=bootstrap, request_timeout_ms=3000)
    await admin.start()
    try:
        g = (await admin.describe_consumer_groups([group]))[0].groups[0]
        return g[2], len(g[5])  # state, members
    except Exception as e:  # noqa: BLE001 - see module docstring
        log.debug("describe %s failed: %s", group, e)
        return "UNKNOWN", 0
    finally:
        await admin.close()


async def consumer_lag() -> list[dict[str, Any]]:
    global _cache
    if _cache and time.monotonic() - _cache[0] < TTL_S:
        return _cache[1]
    bootstrap = get_settings().kafka_bootstrap
    admin = AIOKafkaAdminClient(bootstrap_servers=bootstrap, request_timeout_ms=5000)
    consumer = AIOKafkaConsumer(bootstrap_servers=bootstrap, request_timeout_ms=5000)
    await admin.start()
    await consumer.start()
    try:
        groups = sorted(g for g, _ in await admin.list_consumer_groups())
        out = []
        for g in groups:
            offsets = await admin.list_consumer_group_offsets(g)
            if not offsets:
                continue
            ends = await consumer.end_offsets(list(offsets))
            parts = [{"topic": tp.topic, "partition": tp.partition, "committed": om.offset, "end": ends[tp],
                      "lag": max(0, ends[tp] - om.offset)} for tp, om in offsets.items()]
            state, members = await _describe(bootstrap, g)
            out.append({"group": g, "state": state, "active": state == "Stable", "members": members,
                        "lag": sum(p["lag"] for p in parts),
                        "partitions": sorted(parts, key=lambda p: (-p["lag"], p["topic"], p["partition"]))})
        out.sort(key=lambda x: (not x["active"], -x["lag"], x["group"]))
        _cache = (time.monotonic(), out)
        return out
    finally:
        await consumer.stop()
        await admin.close()
