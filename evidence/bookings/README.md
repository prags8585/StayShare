# Evidence: bookings and reliability (Phase 3, PDF 13.13)

Produced on the team stack (`docker compose up`, seeded), through the gateway on `:8080`.

| File | What it shows | How to reproduce |
|---|---|---|
| `demo_consumer_crash_output.txt` | **Mandatory #2.** Kafka offsets (`kafka-consumer-groups --describe`) before and after a stop and a crash-after-commit; reservation rows; `processed_events`; `booking.pending` counts; exit code 137 | `./scripts/demo_consumer_crash.sh` |
| `sql_dump.txt` | `reservations`, `reservation_status_history`, `processed_events`, `http_idempotency` after a real race: one winner, the loser kept as `REJECTED` with its reason | `python evidence/bookings/make_sql_dump.py` |
| `results.md`, `results.json` | API ack latency, API -> worker -> DB latency, and 1 vs 3 worker throughput | `python evidence/bookings/bench_booking.py` |
| `bench_booking.py` | the harness for the row above | |
| `../../tests/e2e/test_booking_concurrency.py` | **Mandatory #1.** 20 concurrent requests -> exactly 1 PENDING, 19 REJECTED; again with 3 worker replicas; prints trace ids | `make itest` or `pytest -m integration tests/e2e -s` |
| `../../tests/e2e/test_booking_crash_recovery.py` | Mandatory #2 as automated tests (worker down, and crash after commit) | same |
| `../../docs/report/failure-recovery.md` | the explanation to present | |

## Mandatory #1: double-booking prevention (output of the e2e test)

```
20 concurrent requests -> API: 20 x 202, 0 x fast 409 DATE_CONFLICT
worker decisions: {'PENDING': 1, 'REJECTED': 19}
  trace=4616bd15-... reservation=d6f6c474-... guest=57678091 2027-09-13..2027-09-16 PENDING
  trace=c19757a1-... reservation=9260507f-... guest=fde8fb03 2027-09-13..2027-09-16 REJECTED
  ... (18 more REJECTED, one trace id each)
taken ranges in MySQL (PENDING/CONFIRMED): 1
```

With three replicas (`docker compose up -d --scale booking-worker=3`), events deliberately published with 20 different
message keys so they spread over all partitions and all three processes:

```
3 worker replicas, 20 events spread over partitions -> {'PENDING': 1, 'REJECTED': 19}
replicas that decided at least one reservation: ['booking-worker-1', 'booking-worker-2', 'booking-worker-3']
```

Why the second test spreads the keys: requests for one property share a partition (key = `property_id`), so a single
consumer would process them one after another and Kafka ordering alone would hide a broken lock. Spreading them makes
three separate processes really race for the same row, so the **property row lock** (and READ COMMITTED) is what is
being proved. Both protections exist on purpose: Kafka ordering for throughput and fairness, the database lock for
correctness when ordering is not enough (rebalance, replay, a host's availability change).

## Mandatory #2: consumer failure and recovery (excerpt, full output in the txt file)

```
Case A  worker stopped:   lag 1 on partition 2 | reservation rows 0 | /bookings/get = PROCESSING
        worker started:   lag 0                | reservation PENDING (exactly one)
Case B  crash after commit (exit 137): reservation row 1 | processed_events 1 | booking.pending events 0 | lag 1
        restart:                       reservation row 1 | processed_events 1 | booking.pending events 1 | lag 0
        worker log: reservation e44a91cb-... -> PENDING (redelivery: outcome re-published)
```

## Pipeline performance (300 requests, concurrency 32, 30 properties, so no single-property serialisation)

| workers | ack p50 / p95 / p99 | API -> reservation row p50 / p95 / p99 | drain | rows/s |
|---|---|---|---|---|
| 1 | 808 / 1266 / 1377 ms | 7946 / 11127 / 11597 ms | 18.3 s | 16.4 |
| 3 | 993 / 1586 / 1727 ms | 6073 / 10170 / 10196 ms | 12.3 s | 24.4 |

How to read it honestly:
- **The API answers 202 quickly in absolute terms for one request, but under 32 concurrent requests the ack takes about
  0.8 to 1 s.** One uvicorn process does JWT, two reads, a Redis write, a Kafka publish with `acks=all`, an idempotency
  insert and a trace write per request. This is the first bottleneck and it is not the worker.
- **One worker is the second bottleneck:** about 16 reservations per second (about 60 ms per message: a transaction with
  a row lock, 5 statements, a Kafka publish with `acks=all`, a trace write). Rows appear 8 s after the request because
  the queue builds up behind it.
- **Three workers: +49 % throughput, p50 latency -24 %**, not 3x, because the topic has 3 partitions and the arrival
  rate is limited by the single API process. To scale further: more API replicas behind the gateway and more partitions.
- A request for a *busy* property is slower than one for a quiet property, by design: bookings for one property are
  serialised by the row lock. 30 properties were used so this does not dominate the measurement.
