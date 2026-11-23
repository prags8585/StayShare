"""notification-service core (main.md 8.5): which channel gets which event, the connection registry, and stats.

No I/O here except sending on a WebSocket, so routing, fan-out and de-duplication are unit-testable.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from stayshare_common.envelope import Envelope
from stayshare_common.timeutil import iso_z
from stayshare_common.topics import Topics

BOOKING_TOPICS = (
    Topics.BOOKING_PENDING,
    Topics.BOOKING_APPROVED,
    Topics.BOOKING_DECLINED,
    Topics.BOOKING_CANCELLED,
    Topics.BOOKING_EXPIRED,
    Topics.BOOKING_REJECTED,
)
CONSUMED_TOPICS = (
    *BOOKING_TOPICS,
    Topics.AVAILABILITY_UPDATED,
    Topics.MESSAGE_SENT,
    Topics.REVIEW_CREATED,
    Topics.AI_RESULTS,
)

# What anybody looking at a property page may learn about a booking: the dates and that they changed. Never who
# booked, how many guests, the price or the reason.
PUBLIC_BOOKING_FIELDS = ("reservation_id", "property_id", "check_in", "check_out", "from_status", "to_status")

MAX_CHANNELS_PER_CONNECTION = 100
SEND_TIMEOUT_S = 5.0


# ----------------------------------------------------------------------------- routing (main.md 8.5 table)
def routes_for(event_type: str, payload: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """[(channel, payload_to_push)] for one event."""
    out: list[tuple[str, dict[str, Any]]] = []

    def user(uid: Any, body: dict[str, Any] = payload) -> None:
        if uid:
            out.append((f"user:{uid}", body))

    if event_type in BOOKING_TOPICS:
        user(payload.get("guest_id"))
        user(payload.get("host_id"))  # booking.rejected has no host_id: the property was not even reserved
        pid = payload.get("property_id")
        if pid:
            out.append((f"property:{pid}", {k: payload[k] for k in PUBLIC_BOOKING_FIELDS if k in payload}))
    elif event_type == Topics.AVAILABILITY_UPDATED:
        if payload.get("property_id"):
            out.append((f"property:{payload['property_id']}", payload))
    elif event_type == Topics.MESSAGE_SENT:
        if payload.get("thread_id"):
            out.append((f"thread:{payload['thread_id']}", payload))
        user(payload.get("receiver_id"))
    elif event_type == Topics.REVIEW_CREATED:
        user(payload.get("host_id"))
    elif event_type == Topics.AI_RESULTS:
        user(payload.get("guest_id"))  # the AI service adds guest_id when it publishes (Phase 5)
    return out


ROLE_PREFIXES = ("guest", "host")


def user_aliases(channel: str) -> list[str]:
    """Personal events are routed to user:<uuid>. The browser names its own channel after the JWT `sub`, which is
    the full actor id (user:guest:<uuid>), so a push also goes to those names. Only the owner can subscribe to
    them (see routes.can_subscribe), and ids are UUIDs, so this never reaches anyone else."""
    kind, _, ident = channel.partition(":")
    if kind != "user" or ":" in ident:
        return []
    return [f"user:{role}:{ident}" for role in ROLE_PREFIXES]


def own_user_channel(ident: str, actor_id: str) -> bool:
    """`ident` of a user:<ident> channel names this actor: '<uuid>', 'guest:<uuid>' or 'host:<uuid>'."""
    prefix, _, rest = ident.rpartition(":")
    return rest == actor_id and prefix in ("", *ROLE_PREFIXES)


def parse_channel(channel: str) -> tuple[str, str] | None:
    kind, _, ident = channel.partition(":")
    if kind in ("user", "property", "thread") and 0 < len(ident) <= 64:
        return kind, ident
    return None


# ----------------------------------------------------------------------------- de-duplication
class BoundedSeen:
    """Consumer idempotency (stayshare_common.idempotency.ConsumerIdempotency) kept in memory.

    notification-service has no database on purpose: a push is not state. It only has to avoid pushing the SAME
    event twice (Kafka redelivery, a producer retry, a client retry that re-publishes). Old keys fall off the back.
    """

    def __init__(self, capacity: int = 50_000):
        self.capacity = capacity
        self._keys: OrderedDict[tuple[str, str], None] = OrderedDict()

    async def seen(self, group: str, key: str) -> bool:
        return (group, key) in self._keys

    async def mark(self, group: str, key: str, event_id: str, result: str = "OK", session: Any = None) -> None:
        self._keys[(group, key)] = None
        self._keys.move_to_end((group, key))
        while len(self._keys) > self.capacity:
            self._keys.popitem(last=False)


# ----------------------------------------------------------------------------- stats
def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    return round(v[min(len(v) - 1, int(len(v) * p))], 1)


@dataclass
class Stats:
    started: float = field(default_factory=time.time)
    events_received: int = 0
    events_stale: int = 0
    pushes: int = 0
    push_errors: int = 0
    connections_total: int = 0
    # milliseconds from the event's own timestamp (producer) to the moment the frame was written to the socket
    latencies: deque = field(default_factory=lambda: deque(maxlen=5000))

    def snapshot(self, hub: Hub) -> dict[str, Any]:
        lat = list(self.latencies)
        return {
            "uptime_s": round(time.time() - self.started),
            "connections": hub.connection_count(),
            "connections_total": self.connections_total,
            "channels": hub.channel_count(),
            "events_received": self.events_received,
            "events_stale_skipped": self.events_stale,
            "pushes": self.pushes,
            "push_errors": self.push_errors,
            "latency_ms": {
                "samples": len(lat),
                "p50": percentile(lat, 0.5),
                "p95": percentile(lat, 0.95),
                "p99": percentile(lat, 0.99),
                "max": round(max(lat), 1) if lat else None,
            },
        }


# ----------------------------------------------------------------------------- the registry
class Socket(Protocol):
    async def send_text(self, data: str) -> None: ...


@dataclass(eq=False)
class Connection:
    ws: Socket
    actor_id: str  # bare uuid
    channels: set[str] = field(default_factory=set)


class Hub:
    """channel -> connections. One instance per process; everything runs on one event loop."""

    def __init__(self, stats: Stats | None = None):
        self._by_channel: dict[str, set[Connection]] = {}
        self._connections: set[Connection] = set()
        self.stats = stats or Stats()

    def connection_count(self) -> int:
        return len(self._connections)

    def channel_count(self) -> int:
        return len(self._by_channel)

    def subscribers(self, channel: str) -> int:
        return len(self._by_channel.get(channel, ()))

    def register(self, ws: Socket, actor_id: str) -> Connection:
        conn = Connection(ws, actor_id)
        self._connections.add(conn)
        self.stats.connections_total += 1
        self.subscribe(conn, f"user:{actor_id}")  # automatic (8.5)
        return conn

    def subscribe(self, conn: Connection, channel: str) -> bool:
        if channel not in conn.channels and len(conn.channels) >= MAX_CHANNELS_PER_CONNECTION:
            return False
        conn.channels.add(channel)
        self._by_channel.setdefault(channel, set()).add(conn)
        return True

    def unsubscribe(self, conn: Connection, channel: str) -> None:
        if channel == f"user:{conn.actor_id}":
            return  # the personal channel is not optional
        conn.channels.discard(channel)
        members = self._by_channel.get(channel)
        if members is not None:
            members.discard(conn)
            if not members:
                del self._by_channel[channel]

    def remove(self, conn: Connection) -> None:
        """Forget a connection (disconnect, or a failed send). Safe to call twice."""
        self._connections.discard(conn)
        for channel in list(conn.channels):
            members = self._by_channel.get(channel)
            if members is not None:
                members.discard(conn)
                if not members:
                    del self._by_channel[channel]
        conn.channels.clear()

    async def _send(self, conn: Connection, text: str) -> bool:
        try:
            await asyncio.wait_for(conn.ws.send_text(text), SEND_TIMEOUT_S)
            return True
        except Exception:  # noqa: BLE001 - closed socket, slow client, anything: drop it, the client reconnects
            self.stats.push_errors += 1
            self.remove(conn)
            return False

    async def push(self, channel: str, event: Envelope, payload: dict[str, Any]) -> int:
        """Send one event to every connection subscribed to `channel`. Returns how many received it."""
        members = list(self._by_channel.get(channel, ()))
        if not members:
            return 0
        frame = {
            "channel": channel,
            "event_type": event.event_type,
            "trace_id": event.trace_id,
            "event_timestamp": iso_z(event.timestamp),
            "sent_at": iso_z(datetime.now(UTC)),
            "payload": payload,
        }
        text = json.dumps(frame, separators=(",", ":"), default=str)
        results = await asyncio.gather(*(self._send(c, text) for c in members))
        delivered = sum(results)
        if delivered:
            self.stats.pushes += delivered
            self.stats.latencies.append((datetime.now(UTC) - event.timestamp).total_seconds() * 1000)
        return delivered

    async def dispatch(self, event: Envelope) -> int:
        """Route one Kafka event to its channels (main.md 8.5)."""
        total = 0
        for channel, payload in routes_for(event.event_type, event.payload):
            for name in (channel, *user_aliases(channel)):
                total += await self.push(name, event, payload)
        return total


hub = Hub()
