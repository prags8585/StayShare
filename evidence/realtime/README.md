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
| booking request sent -> other browser has the frame (HTTP, Kafka, worker, DB, Kafka, push) | 329 ms | 535 ms |
| `booking.pending` produced -> frame written to the socket (server side) | 42 ms | 83 ms |
| message send (HTTP) -> receiver's frame | 99 ms | 206 ms |
| `message.sent` produced -> frame written (server side) | 37 ms | 117 ms |

Numbers are from the last run (`results.md`, Windows laptop, Docker Desktop, the whole stack of 23 containers running).
An earlier run on a faster machine gave 94 ms / 136 ms for the booking row and 58 ms / 69 ms for messages, so most of the
difference is the machine, not the code. The server-side rows use event timestamps from containers in the same VM, so
they have no clock skew; the other rows use one clock (the test machine).
The browsers' own `ui.metrics notification_latency_ms` reports go to analytics-service (Phase 6, not built yet).

**Duplicates.** The same `Idempotency-Key` sent 3 times: 1 message stored, 1 frame on the thread, 1 on the user channel.
A `/reviews/create` retried 3 times: 1 document, 1 `review.created` notification. A second review with another key is
`409`, a non-guest is `403`, rating 6 is `400`, and the property rating becomes the review's rating exactly once.

**Reconnect.** The watcher disconnects, a booking happens, it reconnects (about 10 ms to open and resubscribe), receives
**no** replay of old events, re-fetches availability (the missed booking is there) and receives the next push.

**Privacy.** A guest outside a thread gets `403` from `/messages/list` and `FORBIDDEN` when subscribing to `thread:<id>`.

## The same thing in real browsers (`ui_two_browsers.py`, screenshots in `ui/`)

Four separate Chromium sessions drive the React pages through the gateway: guest1 watches the property, guest2 books,
guest3 has its live connection cut and submits the same dates, host11 answers a message and approves. Results in
`ui/results.txt`: guest1's calendar strikes out the nights and its button turns off about 1.1 s after guest2 clicks
(click, HTTP, Kafka, worker, push, then the page re-fetches availability and redraws), with no reload; guest3 is refused
with "Those dates were just taken by another booking. Pick other dates."; the host sees the message without a refresh;
guest2 gets a live "Booking confirmed" toast when the host approves.

This run found two bugs that the type-check and build could not:

- `ThreadPage` crashed ("destroy is not a function") in current Chrome: an effect returned the value of
  `scrollIntoView()`, which is now a Promise, and React called it as a cleanup. Fixed with a block body (landed on main in #3).
- Personal live updates never reached the browser. Pages subscribe to `user:<JWT sub>` = `user:guest:<uuid>`, the server
  routed to `user:<uuid>` and refused the other name. Toasts, the live inbox, live host reservations and review alerts
  were all silent (booking status still looked live only because `BookingForm` also polls). notification-service now
  accepts `user:guest:<uuid>` / `user:host:<uuid>` as names of your own channel and pushes to them
  (`services/notification/tests/test_ws.py` covers it, including that nobody can use an alias of another id).

`docs/api/notifications.md` describes the protocol; `services/notification/tests` has 20 unit tests and 18
real-WebSocket tests.
