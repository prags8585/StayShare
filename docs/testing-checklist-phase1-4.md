# Testing checklist: Phases 1–4 (what's built so far)

Use this to check, by hand, everything built up to Phase 4. Each item says **how to check it** and **what the
real Airbnb equivalent is**, so you can judge whether the feature behaves like the product it imitates.

Legend: ✅ verified on 2026-11-25 · ☐ items to tick off yourself before the demo.
**Status:** every ☐ item in section 2 was verified on 2026-11-25 by `scripts/check_phase1_4.py` (76/76) plus the UI
walkthrough in section 5. The ☐ boxes stay as a rehearsal list for the live demo.

---

## 0. Start the project

> The folder `Distributed Project` has a space in its name. `make up`, `make test` and `./scripts/smoke.sh` work,
> but `make seed`, `make event` and `make token` break on the space. Use the commands below instead (or move the
> repo to a path without spaces).

```bash
cd "/Users/prags/Desktop/Distributed Project/airbnb-project-main"
open -a Docker                       # wait until Docker Desktop is running
make up                              # builds + starts 23 containers, waits for health (~3-5 min first time)
docker compose run --rm --no-deps -v "$PWD/scripts:/repo/scripts" -v "$PWD/db:/repo/db" analytics-service python /repo/db/seed/load_seed.py
./scripts/smoke.sh                   # health, login, Kafka -> Mongo, DLQ
cd frontend && npm run dev           # http://localhost:5173
```

| URL | What |
|---|---|
| http://localhost:5173 | the app |
| http://localhost:8090 | Kafka UI (topics, messages, consumer lag) |
| http://localhost:8001/docs … 8006/docs | Swagger for each service |

Accounts: `guest1@stayshare.dev` … `guest150@…`, `host1@stayshare.dev` … `host60@…`, password `password123`
(choose the Guest / Host tab on the login page).

Stop: `make down` (keeps data) · wipe everything: `make reset`.

---

## 1. Automated results (already run)

| Check | Result |
|---|---|
| ✅ Lint (`make lint`) | all checks passed |
| ✅ Shared library tests (envelope, consumer retries, DLQ, idempotency) | 64 passed |
| ✅ user-service | 15 passed |
| ✅ property-service (CRUD, search, cache, availability, consumers) | 94 passed |
| ✅ booking-service + worker (API, state machine, worker) | 80 passed |
| ✅ messaging-service | 15 passed |
| ✅ review-service | 15 passed |
| ✅ notification-service (WebSocket hub) | 33 passed |
| ✅ Smoke test (health ×9, login, event → Mongo, bad event → DLQ) | passed |
| ✅ **Mandatory #1** 20 concurrent bookings, same dates → 1 PENDING, 19 REJECTED | passed |
| ✅ **Mandatory #1** same with 3 booking-worker replicas | passed (all 3 replicas took part) |
| ✅ **Mandatory #2** worker stopped → lag 1 → restart → exactly 1 reservation | passed |
| ✅ **Mandatory #2** crash after DB commit → restart → no duplicate, event re-published | passed |
| ✅ Frontend type-check + production build | ok |
| ✅ **Live acceptance check** `scripts/check_phase1_4.py`: every manual item below, over HTTP + WebSocket | **76/76 passed** |
| ✅ Crash demo `./scripts/demo_consumer_crash.sh` (cases A and B) | passed (after the macOS fix below) |
| ✅ Evidence `bench_realtime.py` (18 checks incl. two-browser 13.4) | 18/18 PASS |
| ✅ Evidence `bench_booking.py` (300 requests, 1 vs 3 workers) | 300/300 stored |
| ✅ Evidence `bench_search.py` (20 240 properties, cache/index/strategy) | completed |
| ✅ UI walkthrough in the browser (guest + host, details in section 5) | passed after 1 bug fix |

Re-run any time (stack must be up):

```bash
.venv/bin/python scripts/check_phase1_4.py                      # 76 live checks, cleans up after itself (~10 s)
make test                                                       # 318 unit/integration tests
.venv/bin/python -m pytest -v -s -m integration tests/e2e      # mandatory #1 and #2 (~2 min)
```

Known, expected: the browser console shows `POST /events/ingest 404`. That endpoint is Phase 6 (analytics), not built yet.

---

## 2. Manual checklist, compared with real Airbnb

### A. Accounts and profiles (Phase 2, user-service)

| ☐ | Check | How | Real Airbnb |
|---|---|---|---|
| ☐ | Sign up as a new guest | `/signup` → create → you are logged in | Sign up with email |
| ☐ | Log in as guest and as host | `/login`, Guest / Host tab | One account can be both; here guest and host are **separate** accounts (simplification) |
| ☐ | Edit profile | `/profile` → change phone, location, preferences → save → reload, still saved | Profile settings |
| ☐ | Wrong password | gives a clear error, no crash | Same |
| ☐ | Delete profile | `/profile` → delete → can't log in again (soft delete, row kept) | Deactivate account |

### B. Search and listings (Phase 2, property-service)

| ☐ | Check | How | Real Airbnb |
|---|---|---|---|
| ☐ | Search by city | `/search` → city "San Jose" | Where |
| ☐ | Dates filter hides booked places | set check-in/out; a property booked on those dates must disappear | Dates: only available stays shown |
| ☐ | Guests, price range, type, rating | combine filters, results respect all of them | Filters panel |
| ☐ | Amenities = "must have **all**" | tick parking + kitchen → every card shows both | Amenities filter |
| ☐ | Save / unsave (wishlist) | ♡ Save on a card → `/saved` shows it → unsave removes it | Wishlists ♥ |
| ☐ | Property detail | title, amenities, price + cleaning fee, rating, host card, availability calendar, reviews | Listing page |
| ☐ | Host: create listing | log in as `host1` → `/host/listings` → new → fill → appears in search | "Airbnb your home" |
| ☐ | Host: edit price | change nightly price → guest searches again → **new price** shows (no stale cache) | Pricing settings |
| ☐ | Host: block dates | `/host/listings/:id/availability` → block range → guest calendar shows them taken | Calendar → block nights |
| ☐ | Can't block dates that are already booked | try to block a range with a CONFIRMED reservation → `409 DATE_CONFLICT` | Airbnb also won't let you block booked nights |
| ☐ | Other host can't edit my listing | (API) update with host2's token → `403` | Same |

**Redis cache (Mandatory #4)**: watch the `X-Cache` badge on the search page / property page.

```bash
GW=http://localhost:8080
T=$(curl -s -X POST $GW/auth/login -H 'content-type: application/json' \
  -d '{"email":"guest1@stayshare.dev","password":"password123","role":"guest"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
Q='{"city":"San Jose","max_price":250,"amenities":["parking","kitchen"],"min_rating":4.5}'
curl -s -o /dev/null -D - -X POST $GW/properties/search -H "Authorization: Bearer $T" -H 'content-type: application/json' -d "$Q" | grep -i x-cache   # MISS
curl -s -o /dev/null -D - -X POST $GW/properties/search -H "Authorization: Bearer $T" -H 'content-type: application/json' -d "$Q" | grep -i x-cache   # HIT
docker compose stop redis      # search still works -> X-Cache: BYPASS
docker compose start redis
```

| ☐ | Check |
|---|---|
| ☐ | First search MISS, repeat HIT |
| ☐ | Host changes price → next search MISS with the new price |
| ☐ | Redis stopped → search still works, `BYPASS` |
| ☐ | Same query with `"strategy":"mongo"` returns the same results (two search strategies, PDF 13.8) |
| ☐ | Numbers for the report: `evidence/properties/results.md` (cache on p50 129 ms vs off 463 ms) |

### C. Booking (Phase 3, booking-service + booking-worker)

| ☐ | Check | How | Real Airbnb |
|---|---|---|---|
| ☐ | Request to book | guest1 → property → pick dates + guests → Request to book → status **PROCESSING** then **PENDING** live | "Request to book" listings |
| ☐ | Too many guests / past dates | clear validation error | Same |
| ☐ | Host approves | host of that property → `/host/reservations` → Approve → guest's `/trips` shows **CONFIRMED** without refresh | Host accepts within 24 h |
| ☐ | Host declines | → DECLINED with reason | Same |
| ☐ | Guest cancels | `/trips/:id` → cancel with reason → CANCELLED | Cancellation (Airbnb also applies a refund policy; **not built** here) |
| ☐ | Double-click "Request" | one reservation only (Idempotency-Key) | Same |
| ☐ | Trips tabs | upcoming / past / cancelled | Trips page |
| ☐ | Hold expiry | PENDING with no host answer expires (24 h by default, `BOOKING_HOLD_MINUTES`) | Requests expire after 24 h |
| ☐ | Watch it in Kafka UI | http://localhost:8090 → topic `booking.requested` → `booking.pending` | (internal) |

Mandatory demos to rehearse live:

```bash
.venv/bin/python -m pytest -s -m integration tests/e2e/test_booking_concurrency.py   # #1 double booking
./scripts/demo_consumer_crash.sh                                                      # #2 crash + recovery (watch Kafka UI)
```

Explain-it notes: property row lock `SELECT … FOR UPDATE` in the worker, `processed_events` written in the same
transaction, outcome re-published on redelivery. Full write-up: `docs/report/failure-recovery.md`.

### D. Messaging, reviews, real time (Phase 4)

Use **two different browsers** (e.g. Chrome + Safari, or one incognito window), because both tabs of one browser share the same login.

| ☐ | Check | How | Real Airbnb |
|---|---|---|---|
| ☐ | Message the host | property page → "Message host" → thread opens in `/messages/:id` | Contact host |
| ☐ | Live delivery | host in browser 2 sees the message appear without refresh | Inbox is live |
| ☐ | Outsider can't read a thread | (API) other guest token → `403` | Same |
| ☐ | Review after a stay | guest1 → `/trips` → Past → Write review → 1–5 stars + text | Review after checkout |
| ☐ | Can't review twice / without staying | second review → `409`; non-guest → `403`; rating 6 → `400` | Same rules |
| ☐ | Host responds to review | host → `/host/reviews` → respond → shows under the review on the listing | Public host response |
| ☐ | Rating updates | after a review, the listing's rating/review count changes | Same |
| ☐ | **Live booking state (PDF 13.4)** | browser 1: guest A on a property page. Browser 2: guest B books those dates → browser 1's calendar greys them out within ~1 s; if A submits anyway → rejected with a clear message | Airbnb shows "dates no longer available" |
| ☐ | Live toasts | booking approved / new message → toast pops up | Push notifications |
| ☐ | Reconnect | stop/start `notification-service` → page reconnects | Same |

Numbers for the report: `evidence/realtime/results.md` (second browser sees dates p50 94 ms).

### E. Platform plumbing (Phase 1)

| ☐ | Check | How |
|---|---|---|
| ☐ | All topics exist | Kafka UI → Topics |
| ☐ | Bad event goes to DLQ | `./scripts/smoke.sh` (last step) or Kafka UI topic `dlq.events` |
| ☐ | Every response has a trace id | `curl -i` any endpoint → `X-Trace-Id` header |
| ☐ | Errors have one shape | e.g. bad login → `{"error":{"code","message","details","trace_id"}}` |

---

## 3. Compared with real Airbnb: what's missing on purpose or not built yet

| Area | Real Airbnb | StayShare now |
|---|---|---|
| Payments, refunds, service fee | Yes | ❌ Not required by the course PDF (only `payment.completed` named as an example topic) |
| Instant Book | Yes | ❌ Every booking is request → host approve |
| Photos | Many per listing | ❌ No listing photos (only guest/host `profile_photo_url`) |
| Map search | Yes | ❌ City + neighbourhood only |
| One account for guest + host | Yes | Separate guest and host accounts |
| Guest / host dashboards | Yes | ❌ Placeholder (Phase 6) |
| Recently viewed / view tracking | Yes | ❌ `/events/ingest` is Phase 6 (that's the 404 in the console) |
| AI assistant | n/a | ❌ Placeholder (Phase 5) |
| Platform / AI dashboards, trace explorer | n/a | ❌ Placeholder (Phase 6) |

---

## 4. Issues found while testing

**Fixed**

1. **Message thread page crashed** (`destroy is not a function`) in current Chrome, so nobody could send messages from
   the UI. `ThreadPage.tsx` used `useEffect(() => bottom.current?.scrollIntoView(...))`; newer Chrome returns a
   Promise from `scrollIntoView`, React took it as the cleanup function and crashed on unmount. Fixed with a block
   body (same defensive change in `LiveBookingBadge.tsx`). The old tests missed it because the UI was only
   type-checked, never run in a current browser.
2. **`scripts/demo_consumer_crash.sh` failed on macOS**: it used GNU `date -d`, which macOS doesn't have, so the
   Mandatory #2 live demo sent empty dates. Now falls back to BSD `date -v`.
3. **Shell scripts lost their execute bit** in the GitHub zip download: `chmod +x scripts/*.sh infra/kafka/*.sh`.

**Open (small)**

4. `make seed`, `make event`, `make token` break when the repo path has a space (`$(CURDIR)` isn't quoted in the
   Makefile). Workaround above. The Makefile is a protected file, so fix it via a small contract PR.
5. `POST /events/ingest` → 404 on every property view (expected until Phase 6).
6. After a guest books, the booking form shows "Those dates overlap an existing booking" under their **own** new
   request. Harmless but confusing.
7. Trips → Past shows a "Review" button even for stays already reviewed (the form then says "You already reviewed
   this stay"). Airbnb shows "Reviewed" instead.
8. Cancel (guest trips, host reservations) asks for the reason with `window.prompt()`. Works in normal browsers, but
   a modal would look better in the demo, and embedded browsers block native prompts.
9. pytest warns `Unknown pytest.mark.integration` (harmless; register the mark in a root `pytest.ini`).

## 5. UI walkthrough done (2026-11-25, Chrome 156)

| Step | Result |
|---|---|
| guest1 logs in → search → `X-Cache` badge | ✅ |
| Property page: price breakdown (3 nights + cleaning + 10 % service fee) | ✅ $990.77 |
| Request to book → PENDING appears live, calendar turns those dates red without refresh | ✅ |
| Message host → thread → send | ✅ after fix 1 |
| host1 → Reservations: sees request with guest message + "answer by" deadline → Approve → Confirmed tab | ✅ |
| host1 → Messages → replies | ✅ |
| host1 → Listings, Availability calendar, Reviews (with existing responses) | ✅ |
| guest1 → Trips shows CONFIRMED | ✅ |
| guest1 → Past trip → write 4-star review → published; already-reviewed stay blocked | ✅ |
| guest1 → Cancel with reason → Cancelled tab shows reason | ✅ |

Test data was reset afterwards (re-seed + test thread removed), so the seed pool is unchanged.

## 6. Benchmark numbers on this Mac (2026-11-25)

Faster than the numbers in `evidence/` (those came from a slower machine); the conclusions are the same.

| Experiment | Result |
|---|---|
| Search p50, cache ON vs OFF | 19 ms vs 80 ms (4.1×), 638 vs 187 req/s |
| Search p50, Redis stopped | 94 ms (BYPASS, still works) |
| Search p50, index OFF | 93 ms (full scan, rows ~21 090 vs ~1 408 with index) |
| Booking pipeline, 1 vs 3 workers | 84 vs 149 rows/s; API→DB p50 1.8 s vs 1.0 s |
| Second browser sees booked dates | p50 17 ms, p95 127 ms |
| Message → receiver | p50 5.5 ms, p95 27 ms |

The team's original `evidence/` files were left untouched. Decide as a team whether to re-run on the demo laptop and
commit those numbers.
