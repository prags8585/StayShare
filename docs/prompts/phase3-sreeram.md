# Phase 3 prompt: Sreeram (Person C)

Paste everything in the block into your AI tool, opened in the repo folder.

```text
I am Sreeram, Person C on the StayShare team. You are helping me build Phase 3 (Bookings and reliability)
in this repo.

First read, fully: main.md (source of truth) and docs/Airbnb_Distributed_Systems_Project.pdf.
Then read what Phase 1 already built: shared/stayshare_common/ (especially kafka.py, idempotency.py,
envelope.py), services/booking/, db/mysql/001_schema.sql (reservations, reservation_status_history,
processed_events, http_idempotency), scripts/samples/booking.*.json, frontend/src/shared/ and
frontend/src/features/bookings/.

Rules (from main.md Section 0 and 4.2):
- Only edit files in: services/booking/, frontend/src/features/bookings/, docs/api/bookings.md,
  evidence/bookings/, perf/jmeter/booking_*.jmx, tests/e2e/test_booking_*.py. You may ADD new files in
  db/mysql/migrations/, docs/decisions/, docs/report/failure-recovery.md and scripts/demo_consumer_crash.sh.
- Never edit protected files (shared/, docker-compose.yml, gateway/, Makefile, db/mysql/001_schema.sql,
  frontend/src/app/, frontend/src/shared/, .github/). If one must change, stop and tell me exactly what and why.
- Use exactly the names in main.md: REST paths (8.4), error codes (8.2), topics/payloads/keys (6.3),
  consumer group "booking-worker", the reservation state machine (7.1), Redis key booking:req:{id}.
- Use stayshare_common: run_consumer, EventProducer/make_event, MySQLIdempotency (mark inside the same
  transaction), HttpIdempotency, ApiError, require_role, trace_step.
- Properties, guests and hosts belong to Person B: only READ those tables. The property row lock
  (SELECT ... FROM properties WHERE property_id=? FOR UPDATE) is the shared lock both of us use.

Build everything in main.md "Phase 3, Person C", including:
- POST /bookings/request returning 202 and publishing booking.requested (key = property_id).
- booking-worker (replace the stub in services/booking/app/worker.py) following the 5 transaction steps in
  Phase 3 exactly; approve/decline/cancel with the state machine and history; expiry job; byProperty/byGuest.
- Mandatory #1: 20 concurrent requests for the same dates -> exactly 1 PENDING (also with 3 worker replicas).
- Mandatory #2: consumer crash before the DB write and after the DB commit (CRASH_AFTER_COMMIT=1) -> no lost
  or duplicate reservation; scripts/demo_consumer_crash.sh and docs/report/failure-recovery.md.
- Frontend pages in features/bookings (replace the placeholders).
- docs/api/bookings.md (Deliverable A).

Work in small steps. Before writing code, list: what already exists, what is missing, and the files you will
create. After each step: run `make lint test`, and for worker changes `make up`, `make logs S=booking-worker`
and a real request through http://localhost:8080; then give me a commit message. Every item in Phase 3's
Definition of Done needs an automated test or reproducible script. Explain your design decisions briefly so
I can defend them live (PDF 13.15).
```
