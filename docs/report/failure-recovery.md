# Failure recovery: booking-worker (Mandatory feature #2, PDF 13.14)

Feature: **Kafka consumer failure and recovery.** A booking request goes API -> Kafka `booking.requested` ->
`booking-worker` -> MySQL -> Kafka `booking.pending` / `booking.rejected`. This document shows what happens when the
worker is down or dies in the worst possible moment, why nothing is lost or duplicated, and how to demo it live.

## The guarantee

Kafka delivers **at least once**: a message is redelivered until the consumer commits its offset. We turn that into
**effectively once** by making the database write and the "already processed" marker one atomic step, and by making
a redelivery repeat the *outcome*, not the *decision*.

```
worker, per booking.requested message:                                          failure here is recovered by:
 1  SELECT result FROM processed_events WHERE (booking-worker, idempotency_key)  found -> skip to step 6
 2  SELECT ... FROM properties WHERE property_id=? FOR UPDATE   (property row lock)
 3  overlap check: reservations (PENDING/CONFIRMED) + availability_blocks (BLOCKED)
 4  INSERT reservation (PENDING or REJECTED) + status history + processed_events
 5  COMMIT   ---------------------------- crash window B: DB done, nobody told ---> step 1 on redelivery
 6  publish booking.pending | booking.rejected          (built from the stored row, identical every time)
 7  Kafka offset commit  ---------------- crash window C: told, offset not saved -> step 1, publish again (deduped)
```

Windows A, B, C:

| When the worker dies | What is true | What happens on restart |
|---|---|---|
| **A.** before step 5 (or while it is stopped) | nothing stored, message not acknowledged | Kafka redelivers, step 2-5 run normally. MySQL rolls back a half-done transaction on its own |
| **B.** after step 5, before step 6 | reservation + `processed_events` row committed, **no outcome event sent**, offset not committed | redelivery finds the `processed_events` row (step 1) and **re-publishes the stored outcome**. One reservation, one notification |
| **C.** after step 6, before step 7 | everything done, offset not committed | same as B: the outcome is published a second time with the **same `idempotency_key`** (`booking.pending:<reservation_id>`), downstream consumers skip it |

Design points worth explaining:

1. **`processed_events` is written in the reservation's transaction.** "The booking exists" and "this event was
   handled" can never disagree. (`services/booking/app/dal.py: _process_once`.)
2. **The worker does its own dedupe instead of giving `run_consumer` an idempotency store.** The shared consumer
   would skip a redelivered message *before* our handler runs, so in window B the `booking.pending` event would be lost
   forever. By handling the duplicate ourselves we can re-publish. (`services/booking/app/worker.py`.)
3. **The reservation id is derived from the `Idempotency-Key`** (`uuid5`), so a client retry, a duplicate event and the
   stored reply can never describe two different reservations.
4. **Two duplicate messages racing** (a rebalance can hand the same message to two consumers): the second INSERT hits the
   `UNIQUE(idempotency_key)` / primary key, the transaction rolls back and is retried once, and the retry takes the
   "already processed" path.
5. **Poison messages do not stop the worker.** A malformed envelope goes to `dlq.events` (reason `INVALID_ENVELOPE`),
   a business-impossible one (for example an unknown guest, a foreign-key error) is `NON_RETRYABLE`, a database hiccup is
   retried 3 times with backoff. The worker keeps consuming.

## Case A: the worker is down when a request arrives

Automated: `tests/e2e/test_booking_crash_recovery.py::test_case_a_...`. Live: `scripts/demo_consumer_crash.sh`.

Captured output (`evidence/bookings/demo_consumer_crash_output.txt`):

```
worker STOPPED, request sent -> 202 {"status":"PROCESSING", "trace_id":"6a9441a8-..."}
GROUP           TOPIC              PARTITION  CURRENT-OFFSET  LOG-END-OFFSET  LAG   CONSUMER-ID
booking-worker  booking.requested  0          9               9               0     -
booking-worker  booking.requested  2          11              12              1     -      <- the event waits in Kafka
booking-worker  booking.requested  1          27              27              0     -
reservation rows for the id: 0           /bookings/get -> {"status":"PROCESSING"}  (answered from Redis booking:req:<id>)

worker STARTED
booking-worker  booking.requested  2          12              12              0     booking-worker-d3c368e8-...
reservation: PENDING, version 1  (exactly one)
```

The user sees `PROCESSING` the whole time, never an error. The request is not lost because it is in Kafka, the
retention is far longer than any outage we would ride out, and the consumer group remembers its position.

## Case B: crash after the DB commit, before the offset commit

Reproduce with the failure hook `CRASH_AFTER_COMMIT=1` (`os._exit(137)`: no cleanup, like a power cut). It only acts on
the *first* processing of a message, never on a redelivery, so the restarted worker recovers.

Captured output (same file), exit code from `docker inspect`:

```
crash worker: exited, exit code 137
reservation row (committed before the crash):   PENDING, version 1
processed_events (same transaction):            booking-worker | demo-B-16091 | PENDING
booking.pending events for this reservation:    0            <- nobody was notified
consumer group:  partition 2   CURRENT-OFFSET 12   LOG-END-OFFSET 13   LAG 1     <- offset never committed

restart (no crash flag): Kafka redelivers the message
consumer group:  partition 2   CURRENT-OFFSET 13   LOG-END-OFFSET 13   LAG 0
reservations with this id:                      1            <- no duplicate
booking.pending events for it:                  1            <- the missing notification was re-published
worker log: reservation e44a91cb-... -> PENDING (redelivery: outcome re-published)
```

Also in unit tests (`services/booking/tests/test_worker.py`): `test_crash_after_commit_before_publish_...` (publisher
dies after the commit), `test_redelivery_does_not_change_a_reservation_that_moved_on`,
`test_duplicate_messages_delivered_concurrently_create_one_reservation`.

`CRASH_BEFORE_COMMIT=1` shows window A: the process dies with the transaction open; MySQL rolls it back, so
the table is untouched and the redelivery is processed from scratch.

## How to demo it live (about 4 minutes)

1. `make up && make seed`, open Kafka UI `http://localhost:8090` -> consumer group `booking-worker`.
2. `./scripts/demo_consumer_crash.sh` (narrates each step; it creates its own host, property and guest and removes
   them at the end).
3. Say: "At-least-once delivery plus an atomic dedupe row gives effectively-once. The reservation and the
   `processed_events` row commit together, so after a crash the redelivery is recognised and only the lost
   notification is repeated."
4. If asked "why not Kafka transactions / exactly-once?": the effect is in MySQL, which Kafka's transactions cannot
   enrol; an idempotent consumer with a transactional dedupe table is the standard answer.

## Related failure modes covered

| Failure | Behaviour | Where tested |
|---|---|---|
| Kafka down when the API publishes | `503 SERVICE_UNAVAILABLE`, nothing stored, retry with the same `Idempotency-Key` works | `test_broker_down_is_503_...` |
| Kafka down when an approve/decline/cancel publishes | state change is committed, `503`; replaying the same key re-publishes the event | `test_transition_idempotency_replay` |
| Client double-click / network retry | same key -> stored reply, one reservation, one event | `test_duplicate_http_request_...` |
| MySQL error in the worker | `TransientError`, retried 3x with backoff (0.5, 1, 2 s), then `dlq.events` | `test_database_outage_is_retried_then_succeeds` |
| Malformed `booking.requested` | `dlq.events` (`INVALID_ENVELOPE`), worker continues | `test_malformed_event_goes_to_the_dlq...` |
| Guest does not exist | `NON_RETRYABLE` -> `dlq.events`, nothing stored | `test_event_for_an_unknown_guest...` |
| Two workers race for one property | the property row lock serialises them; READ COMMITTED shows the loser the winner's row | `test_20_concurrent_...`, `tests/e2e/test_booking_concurrency.py` |
| Hold never answered | expiry job: `EXPIRED` + `booking.expired` | `test_expiry_job_...` |
