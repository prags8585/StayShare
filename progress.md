# StayShare Progress Tracker

Last updated: 2026-11-22. Deadline: **Wed Nov 25, 2026**. Source of truth for contracts: [main.md](main.md).

## 1. Status at a glance

| Phase | Area | Original owner | State | Verified how |
|---|---|---|---|---|
| 1 | Foundation, contracts, shared library | A (Karthik) | **Done, committed** | shared tests (64), CI |
| 2 | Users, properties, search, Redis cache | B (Vedant) | **Done, merged to main (PR #2)** | 94 property + 15 user tests, search benchmark |
| 3 | Bookings, double-booking, crash recovery | C (Sreeram) | **Done, merged to main (PR #2)** | 80 tests, 4 end-to-end tests, crash demo |
| 4 | Messaging, reviews, real-time notifications | D (Poushali) | **Done, merged to main (PR #2)** | 15 + 15 + 33 tests, live WebSocket run |
| 5 | AI agents and debate | E (Sanjana) | **Done (2026-11-28), branch `phase-5-6`** | 58 AI unit tests, 5 AI e2e tests (mandatory #3 + #5), benchmark, HITL, fairness, self-improvement |
| 6 | Analytics, dashboards, performance | A (Karthik) | **Done (2026-11-29), branch `phase-5-6`** | 10 analytics tests, JMeter: search, indexing, booking, Kafka scaling, failure recovery, AI B/S/K/KR at 100 users |
| 7 | Integration, evaluation, report, demo | All | **Not started** | n/a |

Phases 2 to 4 were implemented in one working session on `main` (not on feature branches), so they exist only in Sreeram's working copy. **Nothing from Phases 2-4 is pushed yet.** First action: commit on a branch and open a PR so the team can review.

## 2. Per teammate

| Person | Assigned | Where it stands | What they should do next |
|---|---|---|---|
| **Karthik (A)** | Phase 1, Phase 6 | Phase 1 done. Phase 6 done (2026-11-29): analytics API + worker, consumer lag, trace explorer, guest / host / platform / AI dashboards, all PDF Section 9 experiments and the slide 5-6 AI comparison run with JMeter; see `docs/report/performance.md`. | Rehearse the dashboards for the demo. |
| **Vedant (B)** | Phase 2 | Merged to main (PR #2): user + property services, search, cache, frontend pages. | Review the Phase 2 PR. Re-run `evidence/properties/bench_search.py`. Confirm cache and index numbers for the report. |
| **Sreeram (C)** | Phase 3 | Merged to main (PR #2): booking API, worker, expiry, UI. | Run `scripts/demo_consumer_crash.sh` for the demo. |
| **Poushali (D)** | Phase 4 | Merged to main (PR #2). Verified in real browsers (`evidence/realtime/ui_two_browsers.py`, screenshots in `evidence/realtime/ui/`); fixed personal live updates (`user:` channel name) never reaching the browser. | Phase 7: adjudicate B/C benchmark labels; rehearse a live change request. |
| **Sanjana (E)** | Phase 5 | Built: ai-service, 6 agents, harness, live debate UI, eval scripts. See `docs/report/evaluation.md`. | Review the code and `docs/report/evaluation.md`. Optional: a second human labeler to replace the LLM / rule-completed labels. |

## 3. Done and verified

**Phase 1:** repo layout, Docker Compose stack, gateway, schema and seeds (969 reservations, 716 reviews), Kafka topics, shared library (envelope, producer, consumer with retries and DLQ, idempotency, auth, tracing), frontend shell.

**Phase 2:**
- Guests and hosts CRUD, soft delete, JWT login; property CRUD with version locking; availability block/unblock.
- Search with all filters and two strategies (MySQL, Mongo) that return identical results.
- Redis cache with circuit breaker. Measured on 20,240 properties: cache on p50 129 ms vs off 463 ms (3.6x); index off p50 691 ms; Redis down behaves like cache off.
- Consumers: `user-counters`, `property-search-sync`, `property-cache-invalidator`, `property-rating-updater`.

**Phase 3 (mandatory features):**
- Double-booking: 20 concurrent requests give exactly 1 PENDING and 19 REJECTED, also with 3 workers (property row lock, READ COMMITTED).
- Crash recovery: worker killed after commit; on restart 1 reservation, 1 `booking.pending`, lag 0.
- Full state machine, expiry job, idempotent API. Pipeline: 1 worker about 16 rows/s, 3 workers about 24 rows/s.

**Phase 4:**
- Messaging, reviews (403 / 409 / 400 rules) and a WebSocket notification service.
- Measured: a second browser sees a booking in a median 94 ms; a message reaches the receiver in a median 58 ms; duplicate sends and review retries give one notification; reconnect works.

## 4. Still to do

1. **Review and merge** Phases 5-6 (branch `phase-5-6`); Phases 2-4 are merged (PR #2).
2. **Phase 5**: done; Karthik kept `risk-rules-v2` and `matcher-v2` as candidates (not promoted) on 2026-11-28. Optional: a second person's labels to replace the LLM labeler.
3. **Phase 6**: done (2026-11-29). Numbers in `docs/report/performance.md`; raw results in `perf/results/`, graphs in `perf/graphs/`.
4. **Phase 7** integration pass, final report, demo script run-through.
5. **Placeholders:** `docs/contributions.md`, `docs/original-features.md`.

**Known gaps**
- React pages for Phases 2-3 are verified by type-check and build only, not by a scripted browser test (Phase 4 pages now have one).
- User and property consumers run inside their API processes (the compose file has no worker for them).
- One slow booking (about 1.2 s) appeared in one real-time run and was not investigated.

## 5. How to check and update

- Start: `cp .env.example .env`, `docker compose up -d --build --wait`, then seed.
- Tests: run `python -m pytest` inside each of `shared`, `services/user`, `services/property`, `services/booking`, `services/messaging`, `services/review`, `services/notification`, `services/ai`, `services/analytics`; AI end-to-end: `tests/e2e/test_*ai*.py`, `test_three_debates.py`, `test_agent_faults.py`.
- Evidence scripts: `evidence/properties/bench_search.py`, `evidence/bookings/bench_booking.py`, `evidence/realtime/bench_realtime.py`, `scripts/demo_consumer_crash.sh`.
- API docs: `docs/api/` (users, properties, bookings, messaging, reviews, notifications, ai, analytics).
- Performance: `perf/run.sh` (results in `perf/results/`, report `docs/report/performance.md`); AI evaluation: `eval/` (report `docs/report/evaluation.md`).
- **Updating this tracker:** change the state in section 1 and the person's row in section 2 when you finish something, and write what you verified, not just what you wrote.
