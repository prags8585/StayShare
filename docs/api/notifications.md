# Notification service (WebSocket) (Deliverable A, owner D)

`ws://localhost:8080/ws?token=<jwt>` through the gateway (service `:8006`). No database: it turns Kafka events into
pushes for the browsers connected to **this** process. Plus `GET /ws/stats` (connections, pushes, push latency).

## Connect

- The token is the same JWT as for REST. A missing, forged or expired token is closed with **code 4401**
  (the socket is accepted first so the browser can read the close code).
- The server sends `{"type": "connected", "subscription": "user:<your id>", "actor_id": "guest:<id>"}` and has already
  subscribed you to `user:<your id>`. You cannot unsubscribe from it.

## Client to server

```json
{"action": "subscribe",   "channel": "property:<id>" }     -> {"type": "subscribed",   "subscription": "..."}
{"action": "unsubscribe", "channel": "thread:<id>" }       -> {"type": "unsubscribed", "subscription": "..."}
{"action": "ping"}                                          -> {"type": "pong"}
```

Anything else gets `{"type": "error", "code": "VALIDATION_ERROR" | "FORBIDDEN" | "RATE_LIMITED", "message": ...}` and the
connection stays open. Rules: `property:<id>` is open to any logged-in user; `thread:<id>` only to the two participants
(checked in Mongo; unknown thread = `FORBIDDEN`); `user:<id>` only your own. At most 100 channels per connection.

Your own user channel has two accepted names: `user:<uuid>` (the routing name, auto-subscribed) and `user:<actor_id>`
(`user:guest:<uuid>` / `user:host:<uuid>`, the JWT `sub`, which is what `frontend/src/shared/ws.ts` callers use). A
personal event is pushed under every name you subscribed to, so the frame's `channel` always matches what you asked for.
Asking for an alias of somebody else's id is `FORBIDDEN`.

## Server to client

A **push** (always has `channel`):

```json
{"channel": "user:<guest>", "event_type": "booking.pending", "trace_id": "...",
 "event_timestamp": "2026-11-22T16:30:00.100Z", "sent_at": "2026-11-22T16:30:00.105Z", "payload": { ... }}
```

`payload` is the Kafka event payload. Control frames (`connected`, `subscribed`, `error`, `pong`) have **no `channel`
key**, so `frontend/src/shared/ws.ts` can never mistake one for a push. The browser measures
`now - event_timestamp` per push and reports it as `ui.metrics notification_latency_ms`.

## Routing (main.md 8.5)

| Event | Channels |
|---|---|
| `booking.pending / approved / declined / cancelled / expired` | `user:<guest>`, `user:<host>`, `property:<property_id>` |
| `booking.rejected` | `user:<guest>`, `property:<property_id>` (it carries no host id: nothing was reserved) |
| `availability.updated` | `property:<property_id>` |
| `message.sent` | `thread:<thread_id>`, `user:<receiver>` |
| `review.created` | `user:<host>` |
| `ai.results` | `user:<guest>` when the payload has `guest_id` (Phase 5) |

**Privacy.** `property:<id>` is public, so booking events pushed there are cut down to
`reservation_id, property_id, check_in, check_out, from_status, to_status`: never the guest, host, price, party size or
reason. The two parties get the full payload on their `user:` channel.

## Failure behaviour

- **Duplicate delivery.** Kafka redelivers, or a client retry re-publishes `message.sent` / `review.created`: the
  consumer remembers the last 50,000 idempotency keys and pushes each event **once**.
- **Old events are never pushed.** The consumer group is `notification-service-<hostname>` (every replica must see every
  event), and a new group starts at the beginning of each topic. Events older than `NOTIFY_MAX_EVENT_AGE_S`
  (default 120 s) are skipped; after a restart you will see them counted in `events_stale_skipped`.
- **Disconnect / reconnect.** A closed or failing socket is removed from every channel at once (a send has a 5 s limit,
  so one stuck browser never delays the others). A reconnecting browser starts with only `user:<me>`; `ws.ts` reconnects
  with exponential backoff (0.5 s ... 30 s) and re-sends every subscription. **Nothing missed while offline is replayed**:
  pages re-fetch their state (calendar, trips, thread) when they reconnect or load.
- **Kafka down.** The consumer is supervised and restarts every 5 s; open WebSockets stay up meanwhile.
- One replica only (the registry is in memory). Scaling would mean one registry per replica, which is why the group id
  contains the hostname.

## Evidence

`evidence/realtime/` (see its README): booking visible to a second browser in a median 94 ms, a message to the receiver in
a median 58 ms, no duplicate notifications, reconnect, privacy checks.
