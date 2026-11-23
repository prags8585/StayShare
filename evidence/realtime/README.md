# Phase 4 evidence: real-time booking, messages, reviews

Reproduce (stack up and seeded, `docker compose up -d --build`):

```
.venv/Scripts/python evidence/realtime/bench_realtime.py --bookings 20 --messages 40
```

It drives the **real** system through the gateway: HTTP + WebSockets (`ws://localhost:8080/ws`) + Kafka + the real
booking-worker + the real rating updater. It creates a throw-away property, three guests and one past reservation,
and removes them (MySQL and Mongo) when it ends. Exit code 1 if any check fails.

| File | What it is |
|---|---|
| `results.md` / `results.json` | latencies and the PASS/FAIL checks from the last run |
| `ws_frames.jsonl` | frames the browsers received (the browser devtools export equivalent): a booking push on `property:<id>`, a message on `thread:<id>`, control frames |

## What the run shows

**PDF 13.4, two browsers on one property.** Browser 1 only watches `property:<id>`. Browser 2 books. Browser 1 receives
`booking.pending` with the dates (no refresh), and `/properties/availability` lists them as taken (what the calendar draws).
Browser 1 then submits the same dates and is refused at once with `409 DATE_CONFLICT` and
`"Dates 2029-05-10..2029-05-13 are no longer available"`. The frame browser 1 got carries **no** guest id and **no** price.
If a stale submit gets past that pre-check (two requests in flight together), booking-worker rejects it under the property
row lock (`REJECTED`, reason `DATE_CONFLICT`; Phase 3 evidence `evidence/bookings`) and the guest sees it on `user:<me>`.

**Notification latency** (20 bookings, 40 messages, one machine, Docker Desktop):

| measure | p50 | p95 |
|---|---|---|
| booking request sent -> other browser has the frame (HTTP, Kafka, worker, DB, Kafka, push) | 94 ms | 136 ms |
| `booking.pending` produced -> frame written to the socket (server side) | 10 ms | 18 ms |
| message send (HTTP) -> receiver's frame | 58 ms | 69 ms |
| `message.sent` produced -> frame written (server side) | 5 ms | 8 ms |

Numbers are from the last run (`results.md`). A first run of the same script had one slow booking (1173 ms, the p95 of
that run with 20 samples) and otherwise the same medians (88 ms and 59 ms); it was not investigated, so treat the tail as
"usually under 150 ms, occasionally about 1 s". The server-side rows use event timestamps from containers in the same VM,
so they have no clock skew; the other rows use one clock (the test machine).
The browsers' own `ui.metrics notification_latency_ms` reports go to analytics-service (Phase 6, not built yet).

**Duplicates.** The same `Idempotency-Key` sent 3 times: 1 message stored, 1 frame on the thread, 1 on the user channel.
A `/reviews/create` retried 3 times: 1 document, 1 `review.created` notification. A second review with another key is
`409`, a non-guest is `403`, rating 6 is `400`, and the property rating becomes the review's rating exactly once.

**Reconnect.** The watcher disconnects, a booking happens, it reconnects (about 10 ms to open and resubscribe), receives
**no** replay of old events, re-fetches availability (the missed booking is there) and receives the next push.

**Privacy.** A guest outside a thread gets `403` from `/messages/list` and `FORBIDDEN` when subscribing to `thread:<id>`.

## Not covered by this script

The React pages (inbox, thread, review form, live toast and badge) are covered by `tsc` and the production build, not by a
scripted browser run. `docs/api/notifications.md` describes the protocol; `services/notification/tests` has 20 unit tests
and 12 real-WebSocket tests.
