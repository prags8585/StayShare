# Booking service API (Deliverable A, owner C)

Base URL `http://localhost:8080` (gateway), service `:8003`, live docs `http://localhost:8003/docs`.
Gateway prefix `/bookings`. Two processes: **booking-service** (this API) and **booking-worker**
(`python -m app.worker`, Kafka group `booking-worker`). Storage: MySQL `reservations`,
`reservation_status_history`, `http_idempotency`, `processed_events`; Redis `booking:req:{id}`.
Errors use the body of main.md 8.2. Dates are `YYYY-MM-DD`, **`check_out` is exclusive**.

| Endpoint | Who may call | Needs `Idempotency-Key` | Success |
|---|---|---|---|
| `POST /bookings/request` | guests | **yes** | `202 {reservation_id, status: "PROCESSING", trace_id}` |
| `POST /bookings/get` | the guest or host of it | no | Reservation, or `{reservation_id, status: "PROCESSING"}` |
| `POST /bookings/byProperty` | the host of the property | no | paged Reservation |
| `POST /bookings/byGuest` | the guest themself | no | paged Reservation |
| `POST /bookings/approve` | the host of the reservation | **yes** | `200` Reservation (`CONFIRMED`) |
| `POST /bookings/decline` | the host of the reservation | **yes** | `200` Reservation (`DECLINED`) |
| `POST /bookings/cancel` | the guest or the host of it | **yes** | `200` Reservation (`CANCELLED`) |

## State machine (enforced in `services/booking/app/service.py`, unit-tested for every move)

```
(request) --worker--> PENDING --host approve--> CONFIRMED --check_out passed--> COMPLETED
     |                  |  |--host decline--> DECLINED
     |                  |  |--guest/host cancel--> CANCELLED
     |                  |  `--hold_expires_at passed--> EXPIRED
     `--worker conflict--> REJECTED            CONFIRMED --guest/host cancel--> CANCELLED
```

Dates are **taken** while a reservation is `PENDING` or `CONFIRMED`, or an availability block is `BLOCKED`.
Overlap test: `existing.check_in < new.check_out AND new.check_in < existing.check_out`. Any other move
(approving a CANCELLED reservation, cancelling a DECLINED one...) is `409 INVALID_TRANSITION`.

## POST /bookings/request (asynchronous)

Header `Idempotency-Key: <1 to 128 chars>` is required (`400 VALIDATION_ERROR` if missing).
Body `{"property_id", "check_in", "check_out", "guest_count" (1-50), "guest_message"? (<=1000)}`.

```json
POST /bookings/request     Idempotency-Key: 7d3f...      Authorization: Bearer <guest token>
{ "property_id": "cc502a89-...", "check_in": "2026-12-01", "check_out": "2026-12-04", "guest_count": 2 }

202 Accepted  X-Trace-Id: e0e3afec-...
{ "reservation_id": "d8522442-23d5-5d3b-ace9-e0941301756e", "status": "PROCESSING", "trace_id": "e0e3afec-..." }
```

What the API does (it never writes the reservation): validate -> HTTP idempotency check -> read-only pre-check ->
set Redis `booking:req:{id}` = `PROCESSING` (TTL 300 s) -> publish `booking.requested` (message key = `property_id`,
`idempotency_key` = the header) -> store the reply -> `202`. The worker then decides `PENDING` or `REJECTED`.
`reservation_id` is derived from the key (`uuid5`), so the same key always means the same reservation.

| Error | When |
|---|---|
| `400 VALIDATION_ERROR` | no `Idempotency-Key`; `check_out <= check_in`; `check_in` in the past; `guest_count > capacity` (`details.capacity`); missing/invalid fields |
| `401` / `403 FORBIDDEN` | no token / not a guest |
| `404 NOT_FOUND` | unknown property |
| `409 DATE_CONFLICT` | the **fast pre-check** already sees a PENDING/CONFIRMED reservation or a block (`details.conflicts_with {source, check_in, check_out}`). Nothing is queued |
| `409 DUPLICATE_REQUEST` | the same `Idempotency-Key` with a different body, or from a different user |
| `422 UNPROCESSABLE` | property not `ACTIVE` |
| `503 SERVICE_UNAVAILABLE` | Kafka unavailable. Nothing is stored: retry with the **same** key |

**Idempotency:** the same key and body returns the original `202` and the same `reservation_id`; nothing is published
twice and only one reservation can exist.

The pre-check is only an optimisation. Two guests can both pass it; **the worker is the authority** and decides under
the property row lock (below). A request that loses is stored as `REJECTED` with `reason_code` and a message.

## What the booking-worker decides (`booking.requested` -> `booking.pending` | `booking.rejected`)

In **one MySQL transaction at READ COMMITTED**, per message:

1. `SELECT result FROM processed_events WHERE consumer_group='booking-worker' AND idempotency_key=?`: found means a
   redelivery; skip to the publish step with the stored outcome.
2. `SELECT ... FROM properties WHERE property_id=? FOR UPDATE`: the **property row lock**. property-service takes the
   same lock for every availability change (PDF 13.3), so a host block and a booking for one property are serialised.
3. Overlap check against `reservations` (PENDING/CONFIRMED) and `availability_blocks` (BLOCKED).
4. `INSERT` the reservation (`PENDING` with `hold_expires_at = now + BOOKING_HOLD_MINUTES`, or `REJECTED`), a history
   row, and the `processed_events` row.
5. `COMMIT`, then publish the outcome, then the Kafka offset is committed.

Why READ COMMITTED: under MySQL's default REPEATABLE READ the plain SELECT of step 1 fixes the snapshot, and after
waiting for the lock step 3 would still read the old snapshot and miss a booking another worker just committed. That is a
double booking. READ COMMITTED gives every statement a fresh view (proved by `test_worker_waits_for_the_property_row_lock`).

Rejection reasons, checked in this order: `PROPERTY_UNAVAILABLE` (missing or not ACTIVE), `VALIDATION_ERROR`
(past or zero-night dates), `CAPACITY_EXCEEDED`, `DATE_CONFLICT`.

Price (`price_breakdown`): `nights = check_out - check_in`, `subtotal = nights x nightly_price`,
`service_fee = round(0.10 x subtotal, 2)`, `total = subtotal + cleaning_fee + service_fee`, all rounded half-up to cents
from the property's price at decision time.

## POST /bookings/get

`{"reservation_id"}`. Returns the Reservation once the worker wrote it; before that, `{"reservation_id", "status":
"PROCESSING"}` while the Redis marker exists; otherwise `404`. `403` for someone who is neither the guest nor the host.

```json
200 { "reservation_id": "d8522442-...", "property_id": "...", "guest_id": "...", "host_id": "...",
      "check_in": "2026-12-01", "check_out": "2026-12-04", "guest_count": 2,
      "nightly_price": 120.0, "cleaning_fee": 30.0, "total_price": 426.0,
      "price_breakdown": { "nights": 3, "nightly_price": 120.0, "subtotal": 360.0, "cleaning_fee": 30.0,
                           "service_fee": 36.0, "total": 426.0 },
      "booking_datetime": "2026-11-17T10:49:01.707000", "status": "PENDING",
      "hold_expires_at": "2026-11-18T10:49:01.707000", "cancellation_reason": null, "guest_message": null,
      "trace_id": "e0e3afec-...", "version": 1,
      "property_title": "Cozy loft", "property_city": "San Jose", "guest_name": "Ada Lovelace" }
```

`property_title`, `property_city` and `guest_name` are joined in for the UI. For `REJECTED` rows `cancellation_reason`
holds the explanation.

## POST /bookings/byProperty, /bookings/byGuest

`byProperty` `{"property_id", "status"?, "page", "page_size"}` (the property's host; `403`/`404` otherwise).
`byGuest` `{"guest_id", "status"?, "when": "upcoming"|"past"|"all", "page", "page_size"}` (the guest themself).
`upcoming` = `check_out >= today`, `past` = `check_out < today`. Both return `{items, total, page, page_size}`, ordered
by `check_in` descending, `page_size <= 50`.

## POST /bookings/approve, /decline, /cancel

`approve` `{"reservation_id"}`; `decline` `{"reservation_id", "reason"?}`; `cancel` `{"reservation_id", "reason"}`
(**reason required**). Each runs in one transaction: `SELECT ... FOR UPDATE` on the reservation, ownership check, state
machine, `UPDATE ... version = version + 1`, a history row, and the stored HTTP-idempotency reply. The event is
published **after** the commit.

| Error | When |
|---|---|
| `400 VALIDATION_ERROR` | no `Idempotency-Key`; cancel without a reason |
| `403 FORBIDDEN` | wrong role, or not the host / guest of this reservation |
| `404 NOT_FOUND` | unknown reservation |
| `409 INVALID_TRANSITION` | the move is not in the state machine (`details.current_status`); also approving after `hold_expires_at` |
| `409 DUPLICATE_REQUEST` | same key, different request |
| `503` | change saved, event could not be published: retry with the same key (it re-publishes) |

Replaying the same key returns the stored reply and re-publishes the event (consumers skip it by `idempotency_key`).

## Expiry job (inside the worker process, every 60 s)

`PENDING` with `hold_expires_at < now` -> `EXPIRED` + `booking.expired` (actor `system`, original trace id kept);
`CONFIRMED` with `check_out <= today` -> `COMPLETED` (history only: main.md 6.3 has no topic for it). Several worker
replicas can run it: each reservation is re-checked under its row lock, so only one wins.

## Kafka

| Direction | Topic | Key | Payload / notes |
|---|---|---|---|
| publish (API) | `booking.requested` | `property_id` | `reservation_id, property_id, guest_id, check_in, check_out, guest_count, guest_message?`; `idempotency_key` = header |
| publish (worker) | `booking.pending` | `property_id` | adds `host_id, total_price, hold_expires_at`; key `booking.pending:<reservation_id>` |
| publish (worker) | `booking.rejected` | `property_id` | `reason_code, message` |
| publish (API/job) | `booking.approved`, `.declined`, `.cancelled`, `.expired` | `property_id` | `from_status, to_status, reason?`; key `<topic>:<reservation_id>:v<version>` |
| consume | `booking.requested` | | group `booking-worker` |

The trace id is created at the gateway for `/bookings/request` and stays the same through `booking.requested`, the
worker's decision, the history row and the outcome event. The consumers downstream are `property-cache-invalidator`
and `user-counters` (property/user-service), `notification-service` and `analytics-worker`.
