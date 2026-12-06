# StayShare: Airbnb-Style Distributed Booking Platform

> **Course:** Distributed Systems Class Group Project. Full brief: `docs/Airbnb_Distributed_Systems_Project.pdf`
> **Team size:** 5 (Person A to E). **Due:** Wednesday, Nov 25, 2026
> **This file is the single source of truth.** If anything here conflicts with an AI assistant's preference, this file wins. If it conflicts with the PDF, the PDF wins, so tell the team and fix this file with a contract PR.

---

## 0. How to use this file

**Humans:** read Sections 1 to 4 once. Then read your own phase in Section 10 and the contracts in Sections 6 to 8 that your phase touches.

**AI assistants (Claude, GPT, etc.):** you will receive (1) the project PDF, (2) this `main.md`, and (3) the repository at the latest `main` branch. Follow these rules strictly:

1. Read this whole file before writing code.
2. Only create or edit files in the folders that Section 4 assigns to the phase you were asked to work on.
3. Never edit **protected files** (Section 4.2). If one truly needs a change, stop and tell the human, who will open a contract PR.
4. Use **exactly** the names in this file: topics, envelope fields, REST paths, error codes, tables, collections, Redis keys, ports, env vars and libraries. Don't add frameworks, rename things or "improve" the architecture.
5. Use the shared library `stayshare_common` (Section 6.2) for Kafka, idempotency, tracing, auth, errors and config. Don't write your own Kafka wrapper.
6. Every feature in your phase's Definition of Done needs an automated test.
7. Explain your design choices to the human. Section 13.15 of the PDF gives credit only if the team can explain and reproduce each feature live.

Copy-paste prompt template: Section 14.

---

## 1. The project in simple terms

We are building **StayShare**, a mini Airbnb.

- **Guests** create a profile, search properties (location, dates, price, type, capacity, amenities, rating), save favourites, request bookings, message hosts, review stays and see their own dashboard.
- **Hosts** create and manage listings and availability, approve, decline or cancel booking requests, message guests and see a dashboard (occupancy, revenue, funnel, cancellations, ratings, response time).

The professor grades **how it is built** more than how it looks:

1. **Three tiers:** React frontend → separate REST services → MySQL + MongoDB.
2. **Kafka in the middle:** async work goes through Kafka events (for example `booking.requested`), not direct service calls.
3. **An AI recommendation "debate":** several AI agents rank properties on their own. A **Chair** agent finds disagreements, challenges the agents, collects votes and publishes a final pick with dissent notes. **Every agent message goes through Kafka, with no direct agent-to-agent HTTP.** A human approves, edits or rejects the result.
4. **Proof:** dashboards built from real data, JMeter load tests, a 50-request accuracy benchmark (precision@10, recall@10, mean rank) and live failure demos.
5. **Anti vibe-coding (PDF Section 13):** features only count if we demo them live and explain the tradeoffs. Screenshots or pre-recorded videos get no credit.

### 1.1 Five mandatory features (PDF 13.14)

| # | Feature | Owner |
|---|---|---|
| 1 | Concurrent double-booking prevention | C |
| 2 | Kafka consumer failure and recovery | C |
| 3 | Three concurrent AI debates with trace isolation | E |
| 4 | Redis cache invalidation with measured performance impact | B |
| 5 | Agent timeout and partial-result handling | E |

### 1.2 Deliverables (PDF Section 2)

| Deliverable | What | Lead | Lives in |
|---|---|---|---|
| A | API design doc: endpoints, requests, responses, errors, event contracts | Each owner writes their area; A assembles | `docs/api/`, `docs/contracts/` |
| B | Working client, services, Kafka, DBs, tests, run instructions | All | whole repo, `README.md` |
| C | Analytics dashboard from DB records + event logs | A | `services/analytics`, `frontend/src/features/dashboards` |
| D | Performance and scalability report | A leads, each owner writes their experiment | `perf/`, `docs/report/performance.md` |
| E | Final presentation + live demo | All | `docs/report/demo-script.md` |
| (checklist) | Contributions page: every slice mapped to its owner and commits | All | `docs/contributions.md` |
| (13.14) | Three **original** features invented by the team | All, one owner each | `docs/original-features.md` |

---

## 2. Locked technology decisions

These are **final**. Changing any of them needs a contract PR approved by the whole team.

| Area | Decision | Version |
|---|---|---|
| Frontend | React + Vite + TypeScript, Tailwind CSS, React Router, TanStack Query, Recharts, axios | React 18, Node 20 LTS |
| Gateway | Nginx reverse proxy, the single entry point for browser traffic | nginx:1.27-alpine |
| Backend services | Python + FastAPI + Pydantic v2 + Uvicorn | Python 3.11 |
| MySQL driver/ORM | SQLAlchemy 2.0 async + `aiomysql` (pure Python, no compiler needed) | MySQL 8.4 |
| MongoDB driver | Motor (async) | MongoDB 7 |
| Kafka | Apache Kafka in **KRaft** mode (no Zookeeper); Python client `aiokafka` | apache/kafka:3.8.0 |
| Kafka UI | provectuslabs/kafka-ui (for demos and debugging) | latest stable pinned in compose |
| Cache | Redis + `redis.asyncio` | redis:7-alpine |
| LLM | **Ollama** on the host machine (free, local), called over HTTP with `httpx` | model `llama3.1:8b`; fallback `llama3.2:3b` for laptops with ≤8 GB RAM |
| Auth | JWT HS256 (`pyjwt`), passwords hashed with `bcrypt` | n/a |
| Tests | `pytest`, `pytest-asyncio`, `httpx` test client; lint with `ruff` | n/a |
| Load testing | Apache JMeter | 5.6.x |
| Orchestration | Docker Compose v2 + `Makefile` | n/a |
| CI | GitHub Actions | n/a |
| Dependency files | `requirements.txt` per service (pinned versions); shared lib installed with `pip install -e shared/` | n/a |

---

## 3. Architecture

### 3.1 Picture

```
                         ┌──────────────────────────────┐
 Tier 1                  │  React frontend  :5173        │  guest, host, dashboards, AI views
                         └──────────────┬───────────────┘
                                        │ REST + WebSocket (Vite proxy → :8080)
                         ┌──────────────▼───────────────┐
                         │  Nginx gateway  :8080         │  routes by path prefix, adds X-Trace-Id
                         └──────────────┬───────────────┘
 Tier 2  ┌────────┬──────────┬──────────┼──────────┬────────┬──────────┬───────────┬────────────┐
         │ user   │ property │ booking  │ messaging│ review │ notify   │ analytics │ ai-service │
         │ :8001  │ :8002    │ :8003    │ :8004    │ :8005  │ :8006 /ws│ :8007     │ :8008      │
         │  (B)   │  (B)     │  (C)     │  (D)     │  (D)   │  (D)     │  (A)      │  (E)       │
         └───┬────┴────┬─────┴────┬─────┴────┬─────┴───┬────┴────┬─────┴─────┬─────┴─────┬──────┘
             │         │   booking-worker    │         │         │   analytics-worker    │
             └─────────┴──────────┴──── KAFKA (KRaft, 3 partitions/topic) ───┴───────────┘
                                        │
                ┌───────────┬───────────┼────────────┬────────────┬────────────┐
                │ ai-parser │ ai-matcher│ ai-risk    │ ai-fairness│ ai-explainer│ ai-chair   (E)
                └───────────┴───────────┴────────────┴────────────┴────────────┘
                     agents only talk through Kafka topics; they call Ollama for language tasks
 Tier 3   ┌──────────────┐  ┌──────────────┐  ┌────────────┐      ┌───────────────────────────┐
          │ MySQL :3306  │  │ MongoDB      │  │ Redis      │      │ Ollama :11434 (host, not  │
          │ transactional│  │ :27017 docs, │  │ :6379      │      │ in Docker) llama3.1:8b    │
          │ state        │  │ traces, AI   │  │ cache      │      └───────────────────────────┘
          └──────────────┘  └──────────────┘  └────────────┘
```

### 3.2 Services, ports and ownership

| Compose service | Port | Gateway path prefixes | Owner | Writes to |
|---|---|---|---|---|
| `gateway` | 8080 | all | A | n/a |
| `frontend` (dev: `npm run dev` on host) | 5173 | n/a | A shell; features per owner | n/a |
| `user-service` | 8001 | `/auth`, `/guests`, `/hosts` | B | MySQL `guests`, `hosts` |
| `property-service` | 8002 | `/properties` | B | MySQL `properties`, `property_amenities`, `saved_properties`, `availability_blocks`; Mongo `property_search`; Redis |
| `booking-service` (API) | 8003 | `/bookings` | C | MySQL `reservations`, `reservation_status_history`, `http_idempotency` (own rows); Kafka |
| `booking-worker` | none | n/a | C | MySQL `reservations`, `reservation_status_history`, `processed_events` (own rows) |
| `messaging-service` | 8004 | `/threads`, `/messages` | D | Mongo `message_threads`, `messages` |
| `review-service` | 8005 | `/reviews` | D | Mongo `reviews` |
| `notification-service` | 8006 | `/ws` | D | none (Kafka → WebSocket) |
| `analytics-service` (API) | 8007 | `/events`, `/analytics` | A | Kafka (`property.viewed`, `ui.metrics`) |
| `analytics-worker` | none | n/a | A | Mongo `event_log` |
| `ai-service` (API + WS stream) | 8008 | `/ai` | E | Mongo `ai_tasks`, `ai_plans`, `ai_feedback`, `agent_versions`; Kafka |
| `ai-parser`, `ai-matcher`, `ai-risk`, `ai-fairness`, `ai-explainer`, `ai-chair` | none | n/a | E | Mongo `debate_messages`, `ai_plans` (chair), `ai_tasks` (chair) |
| `kafka` | 9092 inside Docker, **9094** from host | n/a | A | n/a |
| `kafka-ui` | 8090 | n/a | A | n/a |
| `mysql` | 3306 inside Docker, **13306** from host | n/a | A | n/a |
| `mongo` | 27017 inside Docker, **27027** from host | n/a | A | n/a |
| `redis` | 6379 inside Docker, **16379** from host | n/a | A | n/a |
| Ollama (host) | 11434 | n/a | E | n/a |

**Golden rule: one writer per table or collection.** Only the listed service writes. Any service may **read** any table or collection (for example, the AI agents read `properties` and `reviews` directly). Exceptions everyone may write: `traces`, `dlq_messages` and `processed_events` (append-only, each service only touches its own rows, via the shared library).

### 3.3 Main flows

**A. Async booking (the required end-to-end async workflow)**

```
UI ──POST /bookings/request (Idempotency-Key)──► booking-service API
      validate input, quick pre-check, create reservation_id, set Redis booking:req:{id}=PROCESSING
      publish booking.requested (key=property_id) ──► Kafka ──► booking-worker (group booking-worker)
      ◄── 202 {reservation_id, status:"PROCESSING", trace_id}
booking-worker: BEGIN; SELECT … FROM properties WHERE property_id=? FOR UPDATE;
      check overlap with reservations (PENDING/CONFIRMED) and availability_blocks (BLOCKED);
      INSERT reservation (PENDING or REJECTED) + history + processed_events row; COMMIT;
      publish booking.pending | booking.rejected; commit Kafka offset
notification-service consumes booking.* ──► WebSocket push to guest, host and property:<id> watchers
Host ──POST /bookings/approve──► booking-service: transaction PENDING→CONFIRMED, publish booking.approved
```

**B. AI recommendation debate**

```
UI ──POST /ai/requests──► ai-service: create task_id + trace_id, store ai_tasks, publish ai.requests
ai-chair: consumes ai.requests → creates plan (ai_plans) → waits for parse
ai-parser: consumes ai.requests → LLM/regex → publishes ai.parsed
ai-matcher, ai-risk, ai-fairness: consume ai.parsed → each ranks independently → debate.round.0
ai-chair: collects round 0 (deadline) → measures disagreement → publishes challenges debate.round.1
agents: answer challenges + vote → debate.round.2
ai-chair: tallies votes / applies decision rule → debate.verdict
ai-explainer: consumes debate.verdict → plain-language explanation → debate.explanation
ai-chair: publishes ai.results (final recommendation, risks, dissent, missing agents)
ai-service: streams every step to UI over WS /ai/tasks/{task_id}/stream; human approves/edits/rejects → ai.approvals
```

---

## 4. Repository layout and ownership

### 4.1 Tree

```
airbnb-project/
├── main.md                         # this file                                   [A, protected]
├── README.md                       # quick start, dev accounts                   [A]
├── Makefile                        # make up/down/seed/test/event/token…         [A, protected]
├── docker-compose.yml              # ALL services pre-declared in Phase 1        [A, protected]
├── .env.example                    # all env vars (Section 9)                    [A, protected]
├── .github/workflows/ci.yml        #                                             [A, protected]
├── gateway/nginx.conf              #                                             [A, protected]
├── scripts/                        # smoke.sh, publish_event.py, make_token.py   [A]
├── shared/                         # Python package stayshare_common            [A, protected]
│   ├── pyproject.toml
│   ├── stayshare_common/{__init__,config,envelope,topics,kafka,idempotency,tracing,auth,errors,db,ids,timeutil}.py
│   └── tests/
├── db/
│   ├── mysql/001_schema.sql        # Section 7.1                                 [A, protected]
│   ├── mysql/migrations/           # NEW timestamped files only                  [anyone]
│   ├── mongo/001_init.js           # Section 7.2                                 [A, protected]
│   └── seed/                       # generate_seed.py, load_seed.py, data/       [A]
├── infra/kafka/create_topics.sh    # Section 6.3                                 [A, protected]
├── docs/
│   ├── Airbnb_Distributed_Systems_Project.pdf
│   ├── contracts/events.md         # topic + payload reference (mirrors 6.3)     [protected]
│   ├── contracts/api-conventions.md                                             [protected]
│   ├── api/{users,properties,bookings,messaging,reviews,notifications,analytics,ai}.md  [area owner]
│   ├── architecture.md             # diagrams, DB justification                   [A]
│   ├── decisions/                  # ADR-NNN-<owner>-<title>.md, new files only   [anyone]
│   ├── report/                     # performance.md, evaluation.md, demo-script.md
│   ├── contributions.md
│   └── original-features.md
├── services/
│   ├── user/            [B]
│   ├── property/        [B]
│   ├── booking/         [C]    # app/ (API) + app/worker.py
│   ├── messaging/       [D]
│   ├── review/          [D]
│   ├── notification/    [D]
│   ├── analytics/       [A]    # app/ (API) + app/worker.py
│   └── ai/              [E]    # app/api, app/harness, app/agents/*
├── frontend/
│   ├── package.json, vite.config.ts, tailwind.config.js, index.html            [A, protected]
│   └── src/
│       ├── app/          # router, layout, nav, auth context                    [A, protected]
│       ├── shared/       # api.ts, ws.ts, types.ts, ui components               [A, protected]
│       └── features/
│           ├── users/  properties/                                              [B]
│           ├── bookings/                                                        [C]
│           ├── messaging/  reviews/  realtime/                                  [D]
│           ├── dashboards/                                                      [A]
│           └── ai/                                                              [E]
├── perf/jmeter/                    # *.jmx plans, results/, graphs/               [A; owners add own plans]
├── eval/                           # benchmark requests, labels, scripts          [E; labelers add label files]
├── evidence/<area>/                # raw Kafka dumps, logs, screenshots for 13.13 [area owner]
└── tests/e2e/                      # cross-service tests (Phase 7)               [all, new files only]
```

### 4.2 Ownership rules

- **Owned folders:** only the owner edits existing files. Anyone may **add** a file to `docs/decisions/`, `db/mysql/migrations/`, `evidence/<own area>/` or `tests/e2e/`.
- **Protected files** change only through a **contract PR**:
  `main.md`, `Makefile`, `docker-compose.yml`, `.env.example`, `.github/`, `gateway/`, `shared/`, `db/mysql/001_schema.sql`, `db/mongo/001_init.js`, `infra/`, `docs/contracts/`, `frontend/src/app/`, `frontend/src/shared/`, and the root config files in `frontend/`.
- **Contract PR:** branch `contract/<topic>`, changes only the contract (plus this file), labelled `contract`, needs approval from A **and** every affected owner, and is announced in the team chat. Keep it tiny so it merges the same day.
- **Schema changes after Phase 1:** add `db/mysql/migrations/<YYYYMMDDHHMM>_<area>_<what>.sql` (for example `202611031530_booking_add_hold_expiry.sql`). `make migrate` applies them in filename order. Never edit `001_schema.sql` after Phase 1 merges.

### 4.3 Standard service layout (every Python service)

```
services/<name>/
├── Dockerfile               # FROM python:3.11-slim; build context is the REPO ROOT (so shared/ is available)
├── requirements.txt
├── app/
│   ├── main.py              # FastAPI app, /health, install_error_handlers, TraceMiddleware, routers
│   ├── api/routes.py        # endpoints only: validate → call dal/service → respond
│   ├── schemas.py           # Pydantic request/response models
│   ├── models.py            # SQLAlchemy models (MySQL) or document helpers (Mongo)
│   ├── dal.py               # data access layer: ALL DB reads/writes go through here (PDF 3.1)
│   ├── service.py           # business logic (state machines, scoring)
│   ├── events.py            # producers + consumer handlers for this service
│   └── worker.py            # (optional) `python -m app.worker` Kafka consumer process
└── tests/
    ├── test_api.py
    └── test_<feature>.py
```

`GET /health` → `200 {"status":"ok","service":"<name>"}` on every service. Compose healthchecks use it.

---

## 5. Team workflow (Git, PRs, CI)

### 5.1 Branches and PRs

- `main` is protected: PR required, 1 approval, CI green, **squash merge**, no force-push.
- Branch names: `feat/<area>-<topic>`, `fix/<area>-<topic>`, `contract/<topic>`, `docs/<topic>`, `phase1/<topic>`.
- Merge **small PRs every 2 to 3 days**. Don't sit on a branch for a week.
- Before opening a PR: `git fetch origin && git rebase origin/main && make lint test`, and run `make up` once.
- PR description: what changed, how to test, which Definition of Done items it covers, screenshots or evidence.
- Commit messages: `<area>: <imperative summary>` (for example `booking: add worker overlap check`).

```bash
git checkout main && git pull
git checkout -b feat/booking-worker
# ...work, commit often...
git fetch origin && git rebase origin/main
make lint test
git push -u origin feat/booking-worker
# open a PR → 1 review → squash merge → delete branch
```

### 5.2 CI (`.github/workflows/ci.yml`)

1. `lint`: `ruff check .`
2. `unit`: `make test` runs `pytest` in `shared/` and then separately inside each `services/<name>/` (each service has its own `app` package and `pytest.ini`, so they cannot share one pytest run). No Docker needed; cross-service tests live in `tests/e2e/` and run with `make itest`
3. `frontend`: `cd frontend && npm ci && npm run build`
4. `smoke`: `docker compose up -d --wait` → `make seed` → `scripts/smoke.sh` (every `/health` returns 200, one valid event is consumed, one malformed event lands in `dlq.events`) → `pytest -m integration`

### 5.3 Never blocked: mock instead of waiting

- **Seed data** (Phase 1) gives everyone users, hosts, properties, past reservations and reviews from day one.
- `make event TOPIC=booking.pending FILE=scripts/samples/booking.pending.json` publishes any valid sample event, so D can build notifications before C's worker exists.
- `make token ROLE=guest` / `ROLE=host` prints a JWT for curl and Postman testing.
- Sample payloads for **every** topic live in `scripts/samples/<topic>.json` (Phase 1).

### 5.4 Weekly integration (Sundays: Nov 1, Nov 8, Nov 15)

Everyone pulls `main`, runs `make reset up seed`, and walks through the demo script (Section 12) together. Anything broken becomes a `fix/` branch the same day.

---

## 6. Contracts: Kafka

### 6.1 Shared event envelope (every Kafka message)

```json
{
  "event_id": "7c0f8a7e-3b8e-4a40-9f7c-1d2b6f0b9a11",
  "event_type": "booking.requested",
  "schema_version": 1,
  "trace_id": "0b6c1f9e-6c55-4f8f-8a3e-2f0f1f4d5e66",
  "timestamp": "2026-10-21T18:00:00.123Z",
  "actor_id": "guest:2f1d…",
  "entity": { "entity_type": "reservation", "entity_id": "a91e…" },
  "payload": { },
  "idempotency_key": "booking.requested:a91e…"
}
```

| Field | Rule |
|---|---|
| `event_id` | UUID v4, unique per message |
| `event_type` | **Must equal the topic name** |
| `schema_version` | integer, starts at 1 |
| `trace_id` | UUID; created at the first HTTP request (gateway `X-Trace-Id`) and **never changes** across the workflow, including every debate round |
| `timestamp` | UTC ISO-8601 with `Z`, millisecond precision |
| `actor_id` | `guest:<uuid>`, `host:<uuid>`, `service:<service-name>` or `system` |
| `entity` | `{entity_type, entity_id}`; entity_type ∈ `guest, host, property, availability, reservation, thread, message, review, ai_task, dlq, metric` |
| `payload` | topic-specific object (Section 6.3) |
| `idempotency_key` | non-empty string; consumers use it to skip duplicates. Default `<event_type>:<entity_id>:<version-or-action>` unless a client `Idempotency-Key` header exists |

Validation happens **before publish** (the producer raises) and **after consume** (an invalid message goes to `dlq.events`, never to the handler).

### 6.2 Shared library `stayshare_common` (built in Phase 1, used by everyone)

```python
from stayshare_common.config import Settings                 # reads env vars (Section 9)
from stayshare_common.envelope import Envelope, Entity, make_event
from stayshare_common.topics import Topics                   # constants, e.g. Topics.BOOKING_REQUESTED
from stayshare_common.kafka import EventProducer, run_consumer, TransientError, NonRetryableError
from stayshare_common.idempotency import MySQLIdempotency, MongoIdempotency
from stayshare_common.tracing import TraceMiddleware, trace_step, current_trace_id
from stayshare_common.auth import Actor, get_current_actor, require_role, create_token
from stayshare_common.errors import ApiError, install_error_handlers
from stayshare_common.db import get_mysql_sessionmaker, get_mongo_db, get_redis
from stayshare_common.ids import new_id                      # uuid4 str
from stayshare_common.app import create_service_app         # FastAPI app with /health, tracing, error handlers
from stayshare_common.kafka import current_record           # inside a handler: topic/partition/offset
from stayshare_common.log import setup_logging               # log lines carry trace=<id>
```

Behaviour:

- `make_event(event_type, entity_type, entity_id, payload, actor_id, trace_id=None, idempotency_key=None) -> Envelope`
- `EventProducer.publish(envelope, key: str)`: validates, `acks="all"`, `enable_idempotence=True`, JSON UTF-8, records a `trace_step(status="PUBLISHED")`.
- `run_consumer(topics, group_id, handler, idempotency, max_retries=3, backoff=(0.5, 1, 2))`:
  1. `enable_auto_commit=False`, `auto_offset_reset="earliest"`.
  2. Parse + validate the envelope. On failure → publish to `dlq.events` (reason `INVALID_ENVELOPE`), insert into Mongo `dlq_messages`, commit the offset.
  3. If `idempotency.seen(group_id, idempotency_key)` → skip handler, record `trace_step(status="DUPLICATE_SKIPPED")`, commit.
  4. Call `handler(envelope)`. `TransientError` → retry with backoff up to `max_retries`, then DLQ (`MAX_RETRIES`). `NonRetryableError` → DLQ immediately (`NON_RETRYABLE`).
  5. The handler is responsible for marking idempotency **inside its own DB transaction** (`idempotency.mark(session, group_id, key, result)`), so the DB write and the dedupe record commit together.
  6. Commit the Kafka offset **only after** the handler succeeds (at-least-once delivery).
  7. Every step writes a `traces` document: `trace_id, service, step, status, latency_ms, error`.
- `TraceMiddleware`: reads or creates `X-Trace-Id`, stores it in a contextvar, echoes it in the response header, and writes a trace step per request.
- `install_error_handlers(app)`: every error becomes the standard error body (Section 8.2).

### 6.3 Topics (created by `infra/kafka/create_topics.sh`: 3 partitions, replication factor 1)

Message **key** rules: `booking.*`, `property.*`, `availability.*`, `review.*` → `property_id`; `message.sent` → `thread_id`; `user.*` → user id; `ai.*`, `debate.*`, `ui.metrics` → `trace_id`; `dlq.events` → original key (or `trace_id`).

| Topic | Producer | Consumer groups | Payload (fields) |
|---|---|---|---|
| `user.created` / `user.updated` | user-service | `analytics-worker` | `user_id, role (guest\|host), changed_fields[]` |
| `property.created` / `property.updated` | property-service | `analytics-worker`, `property-search-sync` | `property_id, host_id, changed_fields[], nightly_price, status, version` |
| `property.deleted` | property-service | `analytics-worker`, `property-search-sync` | `property_id, host_id` |
| `property.saved` | property-service | `analytics-worker` | `property_id, guest_id, saved (bool)` |
| `property.viewed` | analytics-service (`/events/ingest`) | `analytics-worker` | `property_id, guest_id?, source (search\|detail\|ai)` |
| `availability.updated` | property-service | `notification-service`, `analytics-worker` | `property_id, availability_id, start_date, end_date, status (AVAILABLE\|BLOCKED), version` |
| `booking.requested` | booking-service API | `booking-worker`, `analytics-worker` | `reservation_id, property_id, guest_id, check_in, check_out, guest_count, guest_message?` |
| `booking.pending` | booking-worker | `notification-service`, `analytics-worker`, `property-cache-invalidator`, `user-counters` | `reservation_id, property_id, guest_id, host_id, check_in, check_out, guest_count, total_price, hold_expires_at` |
| `booking.rejected` | booking-worker | `notification-service`, `analytics-worker` | `reservation_id, property_id, guest_id, check_in, check_out, reason_code (DATE_CONFLICT\|PROPERTY_UNAVAILABLE\|CAPACITY_EXCEEDED\|VALIDATION_ERROR), message` |
| `booking.approved` / `booking.declined` / `booking.cancelled` / `booking.expired` | booking-service | `notification-service`, `analytics-worker`, `property-cache-invalidator`, `user-counters` | `reservation_id, property_id, guest_id, host_id, check_in, check_out, from_status, to_status, reason?` |
| `message.sent` | messaging-service | `notification-service`, `analytics-worker` | `message_id, thread_id, sender_id, receiver_id, preview (≤100 chars), sent_at` |
| `review.created` | review-service | `property-rating-updater`, `notification-service`, `analytics-worker` | `review_id, reservation_id, property_id, guest_id, host_id, rating (1–5)` |
| `review.responded` | review-service | `analytics-worker` | `review_id, property_id, host_id` |
| `ai.requests` | ai-service | `ai-parser`, `ai-chair`, `analytics-worker` | `task_id, guest_id, request_text, check_in?, check_out?, property_pool ("seed-v1"), agent_versions{}, debug{}?` |
| `ai.parsed` | ai-parser | `ai-matcher`, `ai-risk`, `ai-fairness`, `ai-chair` | `task_id, requirements{city, check_in, check_out, nights, guests, max_nightly_price, required_amenities[], min_rating, property_types[], purpose}, parser_method (llm\|regex), confidence` |
| `debate.round.0` | ai-matcher, ai-risk, ai-fairness | `ai-chair`, `ai-service-stream`, `analytics-worker` | `task_id, agent, agent_version, ranking[{property_id, score (0–1), reasons[], evidence[{source, ref}]}] (top 10), confidence, reflection{checks{}, outcome (KEPT\|REVISED)}` |
| `debate.round.1` | ai-chair | `ai-matcher`, `ai-risk`, `ai-fairness`, `ai-service-stream` | `task_id, disagreement{metric, value, top1_by_agent{}}, challenges[{challenge_id, to_agent, kind (EXPLAIN\|DEFEND\|FAIRNESS), question, about_property_ids[]}]` |
| `debate.round.2` | ai-matcher, ai-risk, ai-fairness | `ai-chair`, `ai-service-stream` | `task_id, agent, responses[{challenge_id, answer, evidence[]}], vote{choice (KEEP\|SWITCH\|ABSTAIN), property_id?, reason}` |
| `debate.verdict` | ai-chair | `ai-explainer`, `ai-service-stream` | `task_id, outcome (CONSENSUS\|RESOLVED_BY_RULE\|PARTIAL), recommended_property_id, top10[], vote_tally{}, decision_rule, dissent[], missing_agents[], rejected_alternative{property_id, why_lower}` |
| `debate.explanation` | ai-explainer | `ai-chair`, `ai-service-stream` | `task_id, explanation_text, measured_evidence[], generated_text_flag (true)` |
| `ai.results` | ai-chair | `ai-service`, `notification-service`, `analytics-worker` | everything in `debate.verdict` + `confidence, reasons[], risks[], explanation_text, status (AWAITING_APPROVAL)` |
| `ai.approvals` | ai-service | `analytics-worker`, `ai-chair` | `task_id, decision (APPROVED\|EDITED\|REJECTED), by_actor, reason?, edited_property_id?` |
| `ui.metrics` | analytics-service (`/events/ingest`) | `analytics-worker` | `metric (notification_latency_ms\|ai_stream_latency_ms\|page_load_ms), value, context{}` |
| `dlq.events` | shared library | `analytics-worker` | `original_topic, consumer_group, reason (INVALID_ENVELOPE\|MAX_RETRIES\|NON_RETRYABLE), error, raw (string), original_trace_id?` |

Consumer group names are **fixed** as listed. Owners: `booking-worker` (C); `property-search-sync`, `property-cache-invalidator`, `property-rating-updater`, `user-counters` (B); `notification-service` (D); `analytics-worker` (A); `ai-*`, `ai-service-stream` (E).

`notification-service` and `ai-service-stream` need **every** message on each replica, so they use group id `<name>-<hostname>`. Run 1 replica of each for the demo.

---

## 7. Contracts: databases

### 7.1 MySQL `stayshare` (strong consistency: identities, listings, money, state transitions)

Written in `db/mysql/001_schema.sql` (Phase 1). All ids are UUID strings `CHAR(36)`. All times are UTC `DATETIME(3)`. Dates are `DATE`, and `end_date` / `check_out` are **exclusive**.

```sql
CREATE TABLE guests (
  guest_id                  CHAR(36) PRIMARY KEY,
  first_name                VARCHAR(80)  NOT NULL,
  last_name                 VARCHAR(80)  NOT NULL,
  email                     VARCHAR(255) NOT NULL UNIQUE,
  password_hash             VARCHAR(255) NOT NULL,
  phone                     VARCHAR(32),
  location                  VARCHAR(255),
  profile_photo_url         VARCHAR(512),
  preferences               JSON,
  saved_properties_count    INT NOT NULL DEFAULT 0,
  booking_count             INT NOT NULL DEFAULT 0,
  profile_created_datetime  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_datetime          DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  deleted_at                DATETIME(3) NULL
);

CREATE TABLE hosts (
  host_id                CHAR(36) PRIMARY KEY,
  name                   VARCHAR(160) NOT NULL,
  email                  VARCHAR(255) NOT NULL UNIQUE,
  password_hash          VARCHAR(255) NOT NULL,
  phone                  VARCHAR(32),
  profile_photo_url      VARCHAR(512),
  verification_status    ENUM('UNVERIFIED','PENDING','VERIFIED') NOT NULL DEFAULT 'UNVERIFIED',
  response_rate          DECIMAL(5,2) NOT NULL DEFAULT 100.00,   -- percent
  response_time_minutes  INT NOT NULL DEFAULT 60,
  host_since             DATE NOT NULL,
  access_level           ENUM('STANDARD','SUPERHOST','ADMIN') NOT NULL DEFAULT 'STANDARD',
  updated_datetime       DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3)
);

CREATE TABLE properties (
  property_id      CHAR(36) PRIMARY KEY,
  host_id          CHAR(36) NOT NULL,
  title            VARCHAR(200) NOT NULL,
  description      TEXT,
  property_type    ENUM('APARTMENT','HOUSE','CONDO','CABIN','VILLA','PRIVATE_ROOM') NOT NULL,
  address_line     VARCHAR(255),
  neighborhood     VARCHAR(120),
  city             VARCHAR(100) NOT NULL,
  state            VARCHAR(64),
  country          VARCHAR(64) NOT NULL DEFAULT 'USA',
  latitude         DECIMAL(9,6),
  longitude        DECIMAL(9,6),
  capacity         TINYINT UNSIGNED NOT NULL,
  bedrooms         TINYINT UNSIGNED NOT NULL DEFAULT 1,
  bathrooms        DECIMAL(3,1) NOT NULL DEFAULT 1.0,
  nightly_price    DECIMAL(10,2) NOT NULL,
  cleaning_fee     DECIMAL(10,2) NOT NULL DEFAULT 0,
  status           ENUM('ACTIVE','INACTIVE','DELETED') NOT NULL DEFAULT 'ACTIVE',
  rating           DECIMAL(3,2) NULL,
  review_count     INT NOT NULL DEFAULT 0,
  version          INT NOT NULL DEFAULT 1,                       -- optimistic locking
  created_datetime DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_datetime DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  CONSTRAINT fk_prop_host FOREIGN KEY (host_id) REFERENCES hosts(host_id),
  CONSTRAINT chk_price CHECK (nightly_price > 0),
  CONSTRAINT chk_capacity CHECK (capacity > 0),
  INDEX idx_prop_search (status, city, nightly_price),
  INDEX idx_prop_type (property_type),
  INDEX idx_prop_capacity (capacity),
  INDEX idx_prop_rating (rating),
  INDEX idx_prop_host (host_id),
  FULLTEXT INDEX ft_prop_text (title, description)
);

-- fixed amenity vocabulary: wifi, kitchen, parking, washer, dryer, air_conditioning, heating, pool,
-- hot_tub, gym, pet_friendly, workspace, tv, ev_charger, self_check_in
CREATE TABLE property_amenities (
  property_id CHAR(36) NOT NULL,
  amenity     VARCHAR(50) NOT NULL,
  PRIMARY KEY (property_id, amenity),
  INDEX idx_amenity (amenity, property_id),
  CONSTRAINT fk_amen_prop FOREIGN KEY (property_id) REFERENCES properties(property_id)
);

CREATE TABLE saved_properties (
  guest_id       CHAR(36) NOT NULL,
  property_id    CHAR(36) NOT NULL,
  saved_datetime DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (guest_id, property_id),
  INDEX idx_saved_prop (property_id),
  CONSTRAINT fk_saved_guest FOREIGN KEY (guest_id) REFERENCES guests(guest_id),
  CONSTRAINT fk_saved_prop  FOREIGN KEY (property_id) REFERENCES properties(property_id)
);

CREATE TABLE availability_blocks (
  availability_id  CHAR(36) PRIMARY KEY,
  property_id      CHAR(36) NOT NULL,
  start_date       DATE NOT NULL,
  end_date         DATE NOT NULL,                                -- exclusive
  status           ENUM('AVAILABLE','BLOCKED') NOT NULL,
  source           ENUM('HOST','SYSTEM','IMPORT') NOT NULL DEFAULT 'HOST',
  note             VARCHAR(255),
  version          INT NOT NULL DEFAULT 1,
  updated_datetime DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  CONSTRAINT chk_block_dates CHECK (end_date > start_date),
  CONSTRAINT fk_block_prop FOREIGN KEY (property_id) REFERENCES properties(property_id),
  INDEX idx_block_range (property_id, start_date, end_date)
);

CREATE TABLE reservations (
  reservation_id      CHAR(36) PRIMARY KEY,
  property_id         CHAR(36) NOT NULL,
  guest_id            CHAR(36) NOT NULL,
  host_id             CHAR(36) NOT NULL,
  check_in            DATE NOT NULL,
  check_out           DATE NOT NULL,                             -- exclusive
  guest_count         TINYINT UNSIGNED NOT NULL,
  nightly_price       DECIMAL(10,2) NOT NULL,
  cleaning_fee        DECIMAL(10,2) NOT NULL,
  total_price         DECIMAL(10,2) NOT NULL,
  price_breakdown     JSON NOT NULL,     -- {nights, nightly_price, subtotal, cleaning_fee, service_fee, total}
  booking_datetime    DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  status              ENUM('PENDING','CONFIRMED','DECLINED','CANCELLED','REJECTED','EXPIRED','COMPLETED') NOT NULL,
  hold_expires_at     DATETIME(3) NULL,
  cancellation_reason VARCHAR(255),
  guest_message       VARCHAR(1000),
  idempotency_key     VARCHAR(128) NOT NULL UNIQUE,
  trace_id            CHAR(36) NOT NULL,
  version             INT NOT NULL DEFAULT 1,
  updated_datetime    DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  CONSTRAINT chk_res_dates CHECK (check_out > check_in),
  CONSTRAINT fk_res_prop  FOREIGN KEY (property_id) REFERENCES properties(property_id),
  CONSTRAINT fk_res_guest FOREIGN KEY (guest_id) REFERENCES guests(guest_id),
  CONSTRAINT fk_res_host  FOREIGN KEY (host_id) REFERENCES hosts(host_id),
  INDEX idx_res_overlap (property_id, status, check_in, check_out),
  INDEX idx_res_guest (guest_id, check_in),
  INDEX idx_res_host (host_id, status)
);

CREATE TABLE reservation_status_history (
  id               BIGINT AUTO_INCREMENT PRIMARY KEY,
  reservation_id   CHAR(36) NOT NULL,
  from_status      VARCHAR(16) NULL,
  to_status        VARCHAR(16) NOT NULL,
  actor_id         VARCHAR(64) NOT NULL,
  reason           VARCHAR(255),
  trace_id         CHAR(36) NOT NULL,
  changed_datetime DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  INDEX idx_hist_res (reservation_id, changed_datetime)
);

-- consumer dedupe (shared library). Each consumer group writes only its own rows.
CREATE TABLE processed_events (
  consumer_group     VARCHAR(64)  NOT NULL,
  idempotency_key    VARCHAR(128) NOT NULL,
  event_id           CHAR(36)     NOT NULL,
  result             VARCHAR(32)  NOT NULL,
  processed_datetime DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (consumer_group, idempotency_key)
);

-- HTTP Idempotency-Key replay store. Each service writes only rows for its own endpoints.
CREATE TABLE http_idempotency (
  endpoint          VARCHAR(64)  NOT NULL,
  idempotency_key   VARCHAR(128) NOT NULL,
  actor_id          VARCHAR(64)  NOT NULL,
  request_hash      CHAR(64)     NOT NULL,
  response_status   INT          NOT NULL,
  response_body     JSON         NOT NULL,
  created_datetime  DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (endpoint, idempotency_key)
);
```

Reservation state machine (enforced in `services/booking/app/service.py`):

```
(request) ──worker──► PENDING ──host approve──► CONFIRMED ──check_out passed──► COMPLETED
     │                  │  ├──host decline──► DECLINED
     │                  │  ├──guest/host cancel──► CANCELLED
     │                  │  └──hold_expires_at passed──► EXPIRED
     └──worker conflict──► REJECTED              CONFIRMED ──guest/host cancel──► CANCELLED
```

**Dates are "taken"** when a reservation is `PENDING` or `CONFIRMED`, or an availability block is `BLOCKED`. Overlap test: `existing.check_in < new.check_out AND new.check_in < existing.check_out`.

### 7.2 MongoDB `stayshare` (flexible documents, logs, traces, AI reasoning)

Created in `db/mongo/001_init.js` with these indexes:

| Collection | Writer | Document shape (main fields) | Indexes |
|---|---|---|---|
| `reviews` | review-service | `review_id, reservation_id, property_id, guest_id, host_id, rating (1–5), review_text, created_datetime, response_text?, response_datetime?, trace_id` | unique `reservation_id`; `{property_id:1, created_datetime:-1}`; `{host_id:1}` |
| `message_threads` | messaging-service | `thread_id, property_id, reservation_id?, participant_ids[2], pair_key ("<sorted ids>:<property_id>"), created_datetime, last_message_at, last_message_preview` | unique `thread_id`; unique `pair_key`; `{participant_ids:1, last_message_at:-1}` |
| `messages` | messaging-service | `message_id, thread_id, sender_id, receiver_id, timestamp, message_text, delivery_status (SENT\|DELIVERED\|READ), idempotency_key, trace_id` | `{thread_id:1, timestamp:-1}`; unique `idempotency_key` |
| `property_search` | property-service | denormalized copy of an ACTIVE property: `property_id, host_id, title, city, neighborhood, property_type, capacity, bedrooms, nightly_price, amenities[], rating, review_count, status, location (GeoJSON Point), version` | unique `property_id`; `{status:1, city:1, nightly_price:1}`; `{amenities:1}`; `{location:"2dsphere"}` |
| `event_log` | analytics-worker | full envelope + `topic, partition, offset, received_at` | unique `event_id`; `{trace_id:1}`; `{event_type:1, timestamp:-1}` |
| `traces` | every service (shared lib) | `trace_id, service, step, status (OK\|ERROR\|RETRY\|DLQ\|DUPLICATE_SKIPPED\|TIMEOUT\|PUBLISHED), latency_ms, timestamp, error?, details{}` | `{trace_id:1, timestamp:1}`; `{service:1, timestamp:-1}` |
| `dlq_messages` | shared lib | `original_topic, partition, offset, consumer_group, reason, error, raw, trace_id?, timestamp` | `{timestamp:-1}`; `{reason:1}` |
| `processed_events` | shared lib (Mongo consumers) | `consumer_group, idempotency_key, event_id, result, processed_at` | unique `{consumer_group:1, idempotency_key:1}` |
| `http_idempotency` | Mongo-backed services | same fields as the MySQL table | unique `{endpoint:1, idempotency_key:1}` |
| `ai_tasks` | ai-service, ai-chair | `task_id, trace_id, plan_id, guest_id, request_text, parsed_request{}, status, agent_versions{}, deadlines{}, missing_agents[], result{}, approval{decision, by, reason, edited_property_id, at}, created_at, updated_at` | unique `task_id`; unique `trace_id`; `{status:1}` |
| `ai_plans` | ai-chair | `plan_id, trace_id, task_id, steps[{step_no, name, input, expected_output, agent, depends_on[], status (PENDING\|RUNNING\|DONE\|FAILED\|SKIPPED), started_at, finished_at, note}], revisions[{at, change, reason}]` | unique `plan_id`; `{trace_id:1}` |
| `debate_messages` | ai agents + chair | `trace_id, task_id, round (0\|1\|2\|verdict\|explanation), agent, kind (OPINION\|CHALLENGE\|RESPONSE\|VOTE\|REFLECTION\|VERDICT\|EXPLANATION\|REJECTED_OUTPUT\|TIMEOUT), payload{}, event_id, created_at` | `{trace_id:1, created_at:1}`; unique `event_id` |
| `ai_feedback` | ai-service | `trace_id, task_id, recommended_property_id, decision, reason, edited_property_id?, agent_versions{}, created_at` | `{decision:1}`; `{trace_id:1}` |
| `agent_versions` | ai-service | `agent, version ("matcher-v2"), config{}, status (CANDIDATE\|ACTIVE\|RETIRED), metrics{}, approved_by?, created_at` | unique `version`; `{agent:1, status:1}` |
| `benchmark_runs` | eval scripts (E) | `run_id, configuration, agent_versions{}, metrics{precision_at_10, recall_at_10, mean_rank}, per_request[], created_at` | `{configuration:1, created_at:-1}` |

### 7.3 Why each database (for the report)

- **MySQL:** users, listings, availability and reservations need ACID transactions, foreign keys, unique constraints and row locks (`SELECT … FOR UPDATE`). These are what prevent double booking and invalid state changes.
- **MongoDB:** reviews, chat messages, event logs, traces and AI debate transcripts are append-heavy, nested and change shape over time. They're read by `trace_id` or `property_id` and don't need multi-row transactions.
- **Redis:** hot, disposable reads (search pages, property detail) where a short TTL plus explicit invalidation is safe.

### 7.4 Redis keys (owner B, except `booking:req:*` owned by C)

| Key | Type / TTL | Meaning |
|---|---|---|
| `search:ver` | integer, no TTL | global search version. `INCR` invalidates every cached search page at once |
| `search:v{ver}:{sha1(normalized_query_json)}` | string JSON, TTL 120 s | one cached search result page |
| `property:{property_id}` | string JSON, TTL 600 s | cached property detail |
| `booking:req:{reservation_id}` | string `PROCESSING`, TTL 300 s | lets `/bookings/get` answer before the worker writes |

Invalidation: after any committed write to a property, its amenities or its availability, property-service runs `DEL property:{id}` and `INCR search:ver`. The `property-cache-invalidator` consumer does the same on `booking.pending|approved|declined|cancelled|expired` and `review.created`. Responses carry `X-Cache: HIT|MISS|BYPASS`. **If Redis is down**, read from the DB, return `BYPASS` and log a warning. The site never fails because the cache is down.

### 7.5 Seed data (Phase 1, deterministic, `random.seed(42)`)

`make seed` loads:

- **240 properties** across 6 cities (San Jose, San Francisco, Oakland, Santa Cruz, Los Angeles, San Diego), 6 property types, prices $60 to $900, varied amenities, plus lat/long.
- **60 hosts** (mix of response rates and host_since dates), **150 guests**.
- **969 reservations** (827 completed, 86 cancelled with some host-cancelled, 56 upcoming confirmed in Nov 2026 to Jan 2027), **716 reviews** in Mongo rated 1 to 5 (one per completed stay at most), **53 host availability blocks**, **271 saved properties**. Exact counts: `db/seed/data/summary.json`; trap property ids for the AI team: `db/seed/data/traps.json`.
- **Deliberate debate traps** so agents disagree: cheap, well-located properties with recent cleanliness or cancellation complaints; high-rated properties with very few reviews (fairness); expensive "popular" properties with many reviews; price outliers; hosts with low response rates.
- **Dev accounts:** `guest1@stayshare.dev` … `guest150@stayshare.dev`, `host1@stayshare.dev` … `host60@stayshare.dev`, all with password `password123`.
- Property pool id: `seed-v1`. **The benchmark always uses this exact pool**, so don't change the generator after Oct 24 without a contract PR.

---

## 8. Contracts: REST APIs

### 8.1 Conventions

- Browser → `http://localhost:8080` (gateway). Paths are **exactly** the PDF paths below. Most are `POST` with a JSON body, as in the PDF.
- Request headers: `Authorization: Bearer <jwt>` (all except `/auth/login`, `/guests/create`, `/hosts/create`, `/health`), `X-Trace-Id` (optional; the gateway or middleware creates one), `Idempotency-Key` (**required** on `/bookings/request|approve|decline|cancel`, `/reviews/create`, `/messages/send`).
- The response always includes header `X-Trace-Id`.
- Lists return `{"items": [...], "total": n, "page": 1, "page_size": 20}`; `page_size ≤ 50`.
- Money is a decimal number with 2 places in USD. Dates are `YYYY-MM-DD`. Times are ISO-8601 UTC.
- Re-sending the same `Idempotency-Key` with the same body returns the **original** response. With a different body it returns `409 DUPLICATE_REQUEST`.

### 8.2 Error body and codes

```json
{ "error": { "code": "DATE_CONFLICT", "message": "Dates 2026-11-20..2026-11-22 are no longer available",
             "details": { "property_id": "…" }, "trace_id": "…" } }
```

| HTTP | code | Use |
|---|---|---|
| 400 | `VALIDATION_ERROR` | missing or invalid fields, check_out ≤ check_in, guest_count > capacity |
| 401 | `UNAUTHENTICATED` | missing or invalid JWT |
| 403 | `FORBIDDEN` | wrong role, or not the owner (for example a host approving someone else's booking) |
| 404 | `NOT_FOUND` | unknown id |
| 409 | `DATE_CONFLICT` | dates taken |
| 409 | `DUPLICATE_REQUEST` | Idempotency-Key reused with a different body |
| 409 | `INVALID_TRANSITION` | for example approving a CANCELLED reservation |
| 409 | `VERSION_CONFLICT` | optimistic-lock version mismatch |
| 422 | `UNPROCESSABLE` | well-formed but business-invalid (for example reviewing a stay that wasn't confirmed) |
| 429 | `RATE_LIMITED` | optional |
| 500 | `INTERNAL_ERROR` | unexpected server error (a bug: never raise this on purpose) |
| 503 | `SERVICE_UNAVAILABLE` | dependency down (Kafka or DB) after retries |
| 504 | `TIMEOUT` | dependency too slow |

### 8.3 Auth

- `POST /auth/login {email, password, role: "guest"|"host"}` → `{access_token, actor_id: "guest:<uuid>", role, expires_in}`
- JWT claims: `sub` = actor_id, `role`, `exp` (8 h). Secret is `JWT_SECRET`. Every service verifies with `get_current_actor` and `require_role("host")`.

### 8.4 Endpoints (minimum from PDF + required extras)

**User service (B)**

| Endpoint | Body | Returns |
|---|---|---|
| `POST /auth/login` | `email, password, role` | token (8.3) |
| `POST /guests/create` | `first_name, last_name, email, password, phone?, location?, profile_photo_url?, preferences?` | `201` Guest |
| `POST /guests/get` | `guest_id` | Guest |
| `POST /guests/update` | `guest_id` + any editable fields | Guest (self only) |
| `POST /guests/delete` | `guest_id` | `{deleted: true}` (soft delete) |
| `POST /guests/search` | `query?, location?, page, page_size` | list of Guest |
| `POST /hosts/create` / `get` / `update` | Host fields | Host |

**Property service (B)**

| Endpoint | Body | Returns |
|---|---|---|
| `POST /properties/create` | all Property fields + `amenities[]` (host) | `201` Property |
| `POST /properties/get` | `property_id` | Property incl. `amenities[]`, host summary; `X-Cache` |
| `POST /properties/update` | `property_id, version` + fields | Property; `409 VERSION_CONFLICT` if stale |
| `POST /properties/delete` | `property_id` | `{deleted: true}` (status DELETED) |
| `POST /properties/search` | `city?, check_in?, check_out?, guests?, min_price?, max_price?, property_types[]?, amenities[]?, min_rating?, host_id?, text?, sort (relevance\|price_asc\|price_desc\|rating), page, page_size, strategy ("mysql" default \| "mongo")` | list of PropertySummary; `X-Cache` |
| `POST /properties/save` | `property_id, saved: bool` (guest) | `{saved}` |
| `POST /properties/saved` | `guest_id` | list (extra) |
| `POST /properties/availability` | `property_id, action ("get"\|"block"\|"unblock"\|"update"), start_date?, end_date?, availability_id?, version?, note?` | `{blocks[], taken_ranges[{check_in, check_out, source: "reservation"\|"block"}]}`; `409 DATE_CONFLICT` if blocking over a CONFIRMED stay; `409 VERSION_CONFLICT` |

**Booking service (C)**

| Endpoint | Body | Returns |
|---|---|---|
| `POST /bookings/request` | `property_id, check_in, check_out, guest_count, guest_message?` (guest) | `202 {reservation_id, status: "PROCESSING", trace_id}`; fast `409 DATE_CONFLICT` if the pre-check already sees a conflict |
| `POST /bookings/get` | `reservation_id` | Reservation, or `{reservation_id, status: "PROCESSING"}` |
| `POST /bookings/byProperty` | `property_id, status?` (host owner) | list |
| `POST /bookings/byGuest` | `guest_id, status?, when ("upcoming"\|"past"\|"all")` | list |
| `POST /bookings/approve` | `reservation_id` (host owner) | Reservation (CONFIRMED) |
| `POST /bookings/decline` | `reservation_id, reason?` (host owner) | Reservation (DECLINED) |
| `POST /bookings/cancel` | `reservation_id, reason` (guest or host of it) | Reservation (CANCELLED) |

`price_breakdown`: `nights = check_out − check_in`, `subtotal = nights × nightly_price`, `service_fee = round(0.10 × subtotal, 2)`, `total = subtotal + cleaning_fee + service_fee`.

**Messaging service (D)**

| Endpoint | Body | Returns |
|---|---|---|
| `POST /threads/open` | `property_id, other_user_id, reservation_id?` | Thread (idempotent by `pair_key`) |
| `POST /threads/get` | `thread_id` | Thread (participants only) |
| `POST /threads/byUser` | `user_id` | list of Thread, newest first |
| `POST /messages/list` | `thread_id, before?, limit (≤50)` | list of Message |
| `POST /messages/send` | `thread_id, message_text (1–2000 chars)` | `201` Message |
| `POST /messages/markRead` | `thread_id, up_to_message_id` | `{updated}` (extra) |

**Review service (D)**

| Endpoint | Body | Returns |
|---|---|---|
| `POST /reviews/create` | `reservation_id, rating (1–5), review_text` (guest of a CONFIRMED/COMPLETED stay) | `201` Review; one per reservation |
| `POST /reviews/get` | `review_id` | Review |
| `POST /reviews/byProperty` | `property_id, page, page_size` | list + `avg_rating` |
| `POST /reviews/respond` | `review_id, response_text` (host of the property) | Review |

**Notification service (D):** WebSocket protocol in 8.5.

**Analytics service (A)**

| Endpoint | Returns |
|---|---|
| `POST /events/ingest` `{event_type: "property.viewed"\|"ui.metrics", entity, payload}` | `202`; publishes to Kafka |
| `GET /analytics/properties/top?metric=views\|bookings\|saves&days=30&limit=10` | ranked list |
| `GET /analytics/funnel?host_id=&days=30` | `{views, saves, requests, confirmed}` |
| `GET /analytics/geo?days=30` | per-city counts and average price |
| `GET /analytics/host/dashboard?host_id=` | occupancy, avg nightly price, revenue trend, cancellations, rating trend, response time, funnel |
| `GET /analytics/guest/dashboard?guest_id=` | bookings over 30 days, status summary, saved activity, avg match score, recommendation approvals |
| `GET /analytics/platform` | events by topic, consumer lag, throughput, errors/retries, DLQ count, rejected envelopes, avg workflow latency |
| `GET /analytics/ai` | agent publication timeline, disagreement sizes, challenge counts, votes, dissent rate, precision/recall, approval categories |
| `GET /analytics/traces/{trace_id}` | every `event_log` + `traces` entry for that trace, ordered by time |

**AI agent service (E)**

| Endpoint | Body | Returns |
|---|---|---|
| `POST /ai/requests` | `request_text, check_in?, check_out?, debug? {delay_agent, delay_ms, invalid_agent}` (debug only if `DEBUG_FAULTS=true`) | `202 {task_id, trace_id, status}` |
| `GET /ai/tasks/{task_id}` | none | task status, plan, agents published, round, missing agents |
| `GET /ai/results/{task_id}` | none | final result (6.3 `ai.results`) + approval |
| `POST /ai/tasks/{task_id}/approve` | `edited_property_id?, reason?` | `{decision: "APPROVED"\|"EDITED"}` |
| `POST /ai/tasks/{task_id}/reject` | `reason` | `{decision: "REJECTED"}` |
| `GET /ai/tasks?trace_id=` | none | lookup |
| `GET /ai/versions` / `POST /ai/versions/{version}/promote` / `POST /ai/versions/{version}/rollback` | promote/rollback need `approved_by` | versions |
| `WS /ai/tasks/{task_id}/stream` | server → client JSON frames | `{type: "status"\|"plan"\|"opinion"\|"challenge"\|"response"\|"vote"\|"verdict"\|"explanation"\|"result"\|"timeout"\|"rejected_output", agent?, round?, data, ts}` |

### 8.5 WebSocket notification protocol (notification-service, D)

- Connect: `ws://localhost:8080/ws?token=<jwt>`. The server auto-subscribes the client to `user:<actor_id>`.
- Client → server: `{"action": "subscribe" | "unsubscribe", "channel": "property:<id>" | "thread:<id>"}`
- Server → client: `{"channel": "...", "event_type": "booking.pending", "trace_id": "...", "event_timestamp": "...", "sent_at": "...", "payload": {...}}`
- Routing:

| Event | Pushed to channels |
|---|---|
| `booking.pending/approved/declined/cancelled/expired/rejected` | `user:<guest>`, `user:<host>`, `property:<property_id>` |
| `availability.updated` | `property:<property_id>` |
| `message.sent` | `thread:<thread_id>`, `user:<receiver>` |
| `review.created` | `user:<host>` |
| `ai.results` | `user:<guest>` |

- Frontend helper (`frontend/src/shared/ws.ts`, Phase 1): `useLiveChannel(channel, onEvent)`. After each push, the client posts `ui.metrics {metric: "notification_latency_ms", value: now - event_timestamp}`.

---

## 9. Environment and run

### 9.1 `.env.example`

```
MYSQL_URL=mysql+aiomysql://stayshare:stayshare@mysql:3306/stayshare
MYSQL_ROOT_PASSWORD=rootpass
MONGO_URL=mongodb://mongo:27017
MONGO_DB=stayshare
REDIS_URL=redis://redis:6379/0
KAFKA_BOOTSTRAP=kafka:9092
JWT_SECRET=dev-secret-change-me
OLLAMA_URL=http://host.docker.internal:11434
OLLAMA_MODEL=llama3.1:8b
LLM_TIMEOUT_S=30
DEBUG_FAULTS=true
BOOKING_HOLD_MINUTES=1440
AI_ROUND0_TIMEOUT_S=60
AI_ROUND2_TIMEOUT_S=45
AI_EXPLAIN_TIMEOUT_S=30
AI_REFLECTION=on
SEARCH_CACHE_TTL_S=120
PROPERTY_CACHE_TTL_S=600
TRACING_ENABLED=true
LOG_LEVEL=INFO
# host-side ports for DB tools (non-default so they never clash with other local databases)
MYSQL_HOST_PORT=13306
MONGO_HOST_PORT=27027
REDIS_HOST_PORT=16379
```

Every service also gets `SERVICE_NAME=<compose service name>`. Compose adds `extra_hosts: ["host.docker.internal:host-gateway"]` so Linux machines can reach Ollama too.

### 9.2 Makefile targets (Phase 1)

| Target | Does |
|---|---|
| `make up` / `make down` / `make reset` | start all (`docker compose up -d --build --wait`) / stop / stop + delete volumes |
| `make topics` | create all Kafka topics (runs automatically in `up`) |
| `make seed` / `make migrate` | load seed data / apply `db/mysql/migrations/*` |
| `make test` / `make lint` | unit tests / ruff |
| `make itest` | integration tests (needs `make up`) |
| `make event TOPIC=… FILE=…` / `make bad-event` | publish a sample valid event / a malformed one |
| `make token ROLE=guest\|host [N=1]` | print a JWT for guestN or hostN |
| `make logs S=booking-worker` | follow one service's logs |
| `make fe` | `cd frontend && npm install && npm run dev` |

### 9.3 Machine setup (Phase 0, everyone)

Install Docker Desktop (give it ≥ 6 GB RAM), Git, Node 20, Python 3.11, JMeter 5.6, and Ollama (https://ollama.com). Then run `ollama pull llama3.1:8b` (or `llama3.2:3b` on low-RAM laptops, and set `OLLAMA_MODEL`).

---

## 10. Phase plan

**Timeline (2026):** Phase 0 Oct 21–22 → Phase 1 Oct 22–27 → Phases 2–6 **in parallel** Oct 28–Nov 15 → Phase 7 Nov 16–22 → rehearse Nov 23–24 → **submit Nov 25**.

**Checkpoints (integration Sundays):** **Nov 1** happy path end to end · **Nov 8** all 5 mandatory features pass their tests · **Nov 15** feature freeze (after this, only bug fixes, tests, docs and evidence).

| Phase | Owner | Dates | Slice |
|---|---|---|---|
| 0 Setup | All | Oct 21–22 | tools, GitHub repo, roles |
| 1 Foundation and contracts | **A** | Oct 22–27 | everything shared |
| 2 Users, properties, search, cache | **B** | Oct 28–Nov 15 | user + property services |
| 3 Bookings and reliability | **C** | Oct 28–Nov 15 | booking API + worker |
| 4 Messaging, reviews, real time | **D** | Oct 28–Nov 15 | messaging, review, notification services |
| 5 AI agents and debate | **E** | Oct 28–Nov 15 | AI service + 6 agents + eval |
| 6 Analytics, observability, performance | **A** | Oct 28–Nov 15 | analytics service, dashboards, JMeter |
| 7 Integration, evaluation, report | All | Nov 16–22 | e2e, benchmark, report, demo |

**During Phase 1 (Oct 22–27), B to E do not write service code.** Instead:
- each writes `docs/api/<area>.md` from Section 8 with full request/response examples (Deliverable A);
- E drafts `eval/requests.json` (50 requests, Section 10.5) and the agent scoring rules;
- the whole team picks the **3 original features** by **Oct 28**, writes `docs/original-features.md`, and gives each an owner (ideas in Section 13).

Every phase below lists **Owns** (folders it may edit), **Inputs** (what already exists), **Build**, **Definition of Done (DoD)** and **Evidence** (what to save in `evidence/<area>/` for PDF 13.13).

---

### Phase 0: Setup (All, Oct 21–22)

- [ ] Everyone installs the tools from 9.3 and runs `ollama run llama3.1:8b "hi"` successfully.
- [x] A creates the GitHub repo (private): https://github.com/prags8585/airbnb-project
- [ ] A adds teammates as collaborators and turns on branch protection for `main` (PR + 1 review + CI).
- [ ] Assign letters A to E to people and write them into the table below via PR.

| Letter | Name | GitHub |
|---|---|---|
| A | Karthik | prags8585 |
| B | Vedant | |
| C | Sreeram | |
| D | Poushali | |
| E | Sanjana | |

---

### Phase 1: Foundation and contracts (Person A, Oct 22–27)

**Goal:** after this phase, `make up && make seed` runs the whole skeleton and every contract in this file exists in code, so B to E can work in parallel without touching shared files.

**Owns:** everything marked `[A]` / protected in Section 4.

**PR 1, due Oct 24: infrastructure + data**
- [ ] `docker-compose.yml` with **every** service from 3.2 (app services as stubs from one template), healthchecks, volumes, `extra_hosts`, `depends_on: condition: service_healthy`.
- [ ] Kafka KRaft single broker: internal listener `kafka:9092`, host listener `localhost:9094`; `infra/kafka/create_topics.sh` creates every topic in 6.3 with 3 partitions; kafka-ui on 8090.
- [ ] `db/mysql/001_schema.sql` (7.1), `db/mongo/001_init.js` (7.2) mounted as init scripts.
- [ ] `db/seed/generate_seed.py` + `load_seed.py` (7.5); `make seed` loads MySQL + Mongo + Mongo `property_search`.
- [ ] `Makefile`, `.env.example`, `README.md` quick start.

**PR 2, due Oct 27: shared code + shells**
- [ ] `shared/stayshare_common` exactly as 6.2, with unit tests: valid/invalid envelope, producer refuses an invalid envelope, consumer sends malformed → DLQ, duplicate idempotency_key → handler called once, transient error → retried 3× then DLQ.
- [ ] `scripts/samples/<topic>.json` for **every** topic + `scripts/publish_event.py` + `scripts/make_token.py` + `scripts/smoke.sh`.
- [ ] Service template: each of the 8 services has the 4.3 layout, `/health`, error handlers, TraceMiddleware, a Dockerfile and an empty router, so owners only fill in their files.
- [ ] `gateway/nginx.conf`: path routing from 3.2, WebSocket upgrade for `/ws` and `/ai/tasks/*/stream`, `X-Trace-Id` set to `$request_id` if missing.
- [ ] Frontend shell: Vite + TS + Tailwind; `vite.config.ts` proxies the PDF prefixes and `/ws` to `:8080`; `src/app/router.tsx` registers **all** routes below pointing to placeholder pages inside each feature folder; `src/shared/api.ts` (`apiPost`, `apiGet` that add JWT, X-Trace-Id and an optional Idempotency-Key), `src/shared/ws.ts` (`useLiveChannel`), `src/shared/types.ts` (TypeScript types for every entity and event in Sections 6–8), a login page, nav with guest/host mode, and basic UI components (Button, Card, Table, Badge, DateRangePicker, EmptyState, ErrorBanner).
- [ ] `.github/workflows/ci.yml` (5.2).
- [ ] `docs/contracts/events.md` + `api-conventions.md` (copies of 6 and 8.1–8.3), `docs/architecture.md` (diagram + 7.3 justification).

Frontend routes (each points to `features/<area>/pages/<Page>.tsx`, owned by that area):

| Route | Page | Owner |
|---|---|---|
| `/login`, `/signup`, `/profile` | users | B |
| `/search`, `/properties/:id`, `/saved` | properties | B |
| `/host/listings`, `/host/listings/new`, `/host/listings/:id`, `/host/listings/:id/availability` | properties | B |
| `/trips`, `/trips/:reservationId`, `/host/reservations` | bookings | C |
| `/messages`, `/messages/:threadId` | messaging | D |
| `/reviews/new/:reservationId`, `/host/reviews` | reviews | D |
| `/dashboard/guest`, `/dashboard/host`, `/dashboard/platform`, `/dashboard/ai`, `/traces`, `/traces/:traceId` | dashboards | A |
| `/assistant`, `/assistant/:taskId`, `/host/assistant` | ai | E |

**DoD:** fresh clone → `cp .env.example .env && make up && make seed` succeeds; `scripts/smoke.sh` passes; Kafka UI shows all topics; `make event` shows up in Kafka UI; `make bad-event` lands in `dlq.events` and Mongo `dlq_messages`; frontend loads and routes to placeholders; login works with `guest1@stayshare.dev` / `password123` (a minimal `/auth/login` stub in user-service is OK, and B replaces it); CI green.

**Hand-off:** post in the team chat: "Phase 1 merged at commit `<sha>`." Everyone rebases.

---

### Phase 2: Users, properties, search, cache (Person B, Oct 28–Nov 15)

**Owns:** `services/user/`, `services/property/`, `frontend/src/features/users/`, `frontend/src/features/properties/`, `docs/api/users.md`, `docs/api/properties.md`, `evidence/properties/`, `perf/jmeter/search_*.jmx`.
**Inputs:** seeded MySQL + Mongo, shared lib, stubs.

**Build**
- [ ] user-service: `/auth/login`, guest + host CRUD (8.4), bcrypt, validation, soft delete, publishes `user.created/updated`. Consumer group `user-counters` updates `guests.booking_count` from `booking.pending` and `booking.cancelled`/`booking.declined` (idempotent).
- [ ] property-service CRUD with `version` optimistic locking; publishes `property.*`; consumer `property-search-sync` keeps Mongo `property_search` in sync.
- [ ] `/properties/search` with every filter from PDF 5.1, including **availability for dates** (exclude properties with taken ranges, 7.1 overlap rule) and amenities "must have all".
- [ ] **Two search strategies** (`strategy=mysql` indexed SQL vs `strategy=mongo` on `property_search`) giving identical results on the same dataset (test).
- [ ] **Redis cache** per 7.4, with `X-Cache` header; consumer `property-cache-invalidator`.
- [ ] Consumer `property-rating-updater`: on `review.created`, recompute `rating`/`review_count` (idempotent), then invalidate the cache.
- [ ] `/properties/availability` with host blocks. **Concurrency rule (PDF 13.3):** every availability write runs in a transaction that first runs `SELECT … FROM properties WHERE property_id=? FOR UPDATE` (the **same lock** the booking worker takes), checks overlap with CONFIRMED/PENDING reservations, and updates blocks with `WHERE availability_id=? AND version=?` (0 rows → `409 VERSION_CONFLICT`). Publish `availability.updated`.
- [ ] Frontend: login/signup/profile; search page with filters + results + save; property detail (subscribes to `property:<id>` via `useLiveChannel` to grey out taken dates); host listings CRUD + availability calendar. Post `property.viewed` via `/events/ingest` on detail view.

**DoD (tests in `services/*/tests`)**
- [ ] CRUD + validation errors + 403 for a non-owner host.
- [ ] Search filter correctness on seed data, and mysql vs mongo parity.
- [ ] **Mandatory #4 Redis:** test shows MISS → HIT; host updates price → next read is MISS with the **new** price (never stale); with Redis stopped, search still works with `BYPASS`.
- [ ] Two concurrent availability updates on the same block: exactly one succeeds, the other gets `409 VERSION_CONFLICT`.
- [ ] Blocking dates that overlap a CONFIRMED reservation → `409 DATE_CONFLICT`.

**Evidence:** JMeter search runs with cache off/on and index on/off (latency p50/p95/p99, throughput); `redis-cli MONITOR` snippet showing hit, miss and invalidation; an ADR for "search strategy choice" with numbers.

---

### Phase 3: Bookings and reliability (Person C, Oct 28–Nov 15)

**Owns:** `services/booking/`, `frontend/src/features/bookings/`, `docs/api/bookings.md`, `evidence/bookings/`, `perf/jmeter/booking_*.jmx`, `tests/e2e/test_booking_*.py`.
**Inputs:** seeded properties and guests, shared lib, sample events.

**Build**
- [ ] API `POST /bookings/request`: validate (dates, capacity, property ACTIVE), HTTP idempotency (`http_idempotency`), quick read-only pre-check (fast 409), create `reservation_id`, set `booking:req:{id}`, publish `booking.requested` with key `property_id` and `idempotency_key = Idempotency-Key header`, return `202`.
- [ ] `booking-worker` (`python -m app.worker`, group `booking-worker`), per event, in **one MySQL transaction**:
  1. `SELECT 1 FROM processed_events WHERE consumer_group='booking-worker' AND idempotency_key=?` → if found, re-publish the stored outcome and stop (safe on redelivery);
  2. `SELECT … FROM properties WHERE property_id=? FOR UPDATE` (**the property row lock**, same as B's);
  3. overlap check against `reservations` (PENDING/CONFIRMED) and `availability_blocks` (BLOCKED);
  4. insert reservation `PENDING` (with `hold_expires_at`) or `REJECTED` + history row + `processed_events` row;
  5. COMMIT → publish `booking.pending` or `booking.rejected` → commit Kafka offset.
- [ ] approve / decline / cancel: transaction with `SELECT … FOR UPDATE` on the reservation, state machine (7.1), `version + 1`, history row, HTTP idempotency, then publish the event after commit. Invalid moves → `409 INVALID_TRANSITION`.
- [ ] Expiry job inside the worker process: every 60 s, PENDING with `hold_expires_at < now` → EXPIRED (publish `booking.expired`).
- [ ] Byproperty/byGuest queries; `/bookings/get` returns `PROCESSING` from Redis before the worker writes.
- [ ] Frontend: request booking from property detail (shows PROCESSING, then live PENDING/REJECTED via `useLiveChannel('user:<me>')`), trips page (upcoming/past/cancelled), host reservations page with approve/decline/cancel.

**DoD**
- [ ] **Mandatory #1 Double booking:** `tests/e2e/test_booking_concurrency.py` fires 20 concurrent `/bookings/request` calls for the same property and dates from 20 guests → exactly 1 PENDING, 19 REJECTED; the DB query shows a single taken range; trace ids printed. Also proves the same result with 3 worker replicas (`docker compose up -d --scale booking-worker=3`).
- [ ] **Mandatory #2 Crash recovery:** script `scripts/demo_consumer_crash.sh`: stop `booking-worker` → send a request → event visible in Kafka UI with lag 1 → start the worker → reservation created once. A second test makes the worker crash **after DB commit, before the offset commit** (env `CRASH_AFTER_COMMIT=1`) → on restart the duplicate is skipped via `processed_events`. Document both cases in `docs/report/failure-recovery.md`.
- [ ] Duplicate HTTP request with the same Idempotency-Key → same response, one reservation.
- [ ] Malformed `booking.requested` → DLQ, worker keeps running.
- [ ] Unit tests for every state transition (valid and invalid).

**Evidence:** Kafka offsets before/after a crash (`kafka-consumer-groups.sh --describe`), SQL dump of reservations + processed_events, logs with trace ids, end-to-end latency (API → worker → DB) for the perf report, 1 vs 3 worker throughput.

---

### Phase 4: Messaging, reviews, real time (Person D, Oct 28–Nov 15)

**Owns:** `services/messaging/`, `services/review/`, `services/notification/`, `frontend/src/features/messaging/`, `frontend/src/features/reviews/`, `frontend/src/features/realtime/`, `docs/api/messaging.md`, `docs/api/reviews.md`, `docs/api/notifications.md`, `evidence/realtime/`.
**Inputs:** seeded reservations and reviews, sample events (use `make event` for booking events until C merges).

**Build**
- [ ] messaging-service: thread open (idempotent by `pair_key`), list, send (Idempotency-Key → unique `idempotency_key`), markRead, participants-only access; publishes `message.sent`.
- [ ] review-service: create (reads `reservations` read-only to check the guest stayed and the stay is CONFIRMED/COMPLETED; one per reservation), byProperty with avg, host respond; publishes `review.created`, `review.responded`.
- [ ] notification-service: FastAPI WebSocket `/ws` (8.5), JWT auth, channel registry, Kafka consumer of the 8.5 topics → push. Handles disconnects and reconnects (client resubscribes).
- [ ] Frontend: inbox + thread view (live via `thread:<id>`); review form after a stay, property reviews list (used inside B's detail page through an exported `<PropertyReviews propertyId>` component from `features/reviews`), host review responses; `features/realtime` exports `<LiveToast>` and `<LiveBookingBadge>` used across pages; latency reporting to `ui.metrics`.

**DoD**
- [ ] Message send → receiver's open browser shows it without refresh.
- [ ] **PDF 13.4 Real-time booking state:** two browsers on the same property; guest 2 books → guest 1's date picker greys out the dates within ~1 s, and guest 1's stale submit is rejected (by C's worker) with a clear message. Notification latency p50/p95 recorded.
- [ ] A duplicate `message.sent` or `review.created` delivery doesn't create a duplicate notification or document.
- [ ] Review rules: non-guest → 403, second review → 409, rating outside 1–5 → 400.

**Evidence:** WebSocket frames (browser devtools export), latency numbers, test output.

---

### Phase 5: AI agents and debate (Person E, Oct 28–Nov 15)

**Owns:** `services/ai/`, `frontend/src/features/ai/`, `eval/`, `docs/api/ai.md`, `docs/report/evaluation.md`, `evidence/ai/`.
**Inputs:** seeded property pool `seed-v1` (MySQL `properties`, `property_amenities`, `availability_blocks`, `reservations`; Mongo `reviews`), shared lib, Ollama.

**Code layout**

```
services/ai/app/
  main.py, api/routes.py, api/stream.py      # REST + WS stream (consumer group ai-service-stream)
  harness/state.py       # task state machine
  harness/plan.py        # plan creation + step tracking (ai_plans)
  harness/validate.py    # Pydantic schemas for every agent output; reject invalid
  harness/deadlines.py   # round timeouts, missing-agent handling
  harness/safety.py      # action allow-list: agents may NOT book, change availability, or message
  harness/reflection.py  # 1 check + 1 revision max
  llm/ollama.py          # httpx client, temperature 0, seed 42, JSON-schema format, 30 s timeout, retries 1
  agents/run.py          # `python -m app.agents.run --agent <name>`
  agents/parser.py  agents/matcher.py  agents/risk.py  agents/fairness.py  agents/explainer.py  agents/chair.py
  agents/coach.py        # optional travel coach
  scoring/*.py           # deterministic scoring functions, configs loaded from agent_versions
config/agent_versions/matcher-v1.yaml, risk-rules-v1.yaml, fairness-v1.yaml, chair-v1.yaml
```

Compose already declares `ai-parser`, `ai-matcher`, `ai-risk`, `ai-fairness`, `ai-explainer` and `ai-chair` (same image, different `--agent`).

**Task states:** `QUEUED → PLANNING → PARSING → ROUND_0 → ROUND_1 → ROUND_2 → DECIDING → EXPLAINING → AWAITING_APPROVAL → APPROVED | EDITED | REJECTED`; error exits `FAILED`, `TIMED_OUT`.

**Plan (chair creates, stored in `ai_plans`, linked by `plan_id` ↔ `trace_id`):** 1 parse the request → 2 retrieve available properties → 3 independent rankings → 4 find disagreements → 5 challenges and responses → 6 re-verify availability of the finalists → 7 explanation → 8 human approval. Each step has input, expected output, agent, depends_on and status. The harness refuses to start a step whose dependency isn't `DONE`. A failed step is retried once, skipped with a note, or stops the task. **It never silently continues.**

**Agents (ranking = deterministic Python; LLM only where noted)**

| Agent | Input | Does | LLM? |
|---|---|---|---|
| parser | `ai.requests` | text → `requirements` JSON (city, dates, nights, guests, max price, amenities, min rating, types, purpose) | yes, JSON-schema; **regex fallback** if the LLM fails or times out |
| matcher | `ai.parsed` | hard filters (ACTIVE, city, capacity, dates free) → score = weights × (amenity coverage, price fit, rating, location) from `matcher-vN` | no |
| risk | `ai.parsed` | risk score from host cancellation rate, complaint keywords in recent reviews (cleanliness, broken, missing, no response, cancelled), price outliers vs city/type median, host response rate; ranks by `match × (1 − risk)` and lists evidence | optional (summarize complaints); keyword fallback |
| fairness auditor | `ai.parsed` (+ round 0 from others) | skeptic: flags rankings correlated with price, review_count, host tenure or neighbourhood; surfaces "good but ignored" properties (meets all constraints, high rating, few reviews); proposes its own top 10 | no |
| explainer | `debate.verdict` | plain-language "why A, why not B, remaining risks"; separates **measured evidence** from **generated text** | yes; template fallback |
| chair | everything | plan, deadlines, disagreement, challenges, votes, decision rule, dissent, final `ai.results` | wording only |

**Debate rules (written decision rule for PDF 7.2)**
- Round 0 is independent: matcher, risk and fairness each publish a top-10 without reading each other (they consume only `ai.parsed`).
- Disagreement = `1 − mean pairwise Jaccard(top-5 sets)`, plus whether the top-1 picks differ. A challenge is required if any top-1 differs **or** disagreement ≥ 0.4. **The fairness auditor always gets at least one challenge.**
- Round 2: each agent answers its challenges with evidence and votes `KEEP` (own top-1), `SWITCH` (to another agent's top-1, named) or `ABSTAIN`, with a reason that cites stored evidence.
- Decision: a candidate with > 50% of non-abstaining votes → `CONSENSUS`. Otherwise `RESOLVED_BY_RULE`: drop candidates whose risk severity is `HIGH` (safety or availability), then pick the highest `0.5 × match + 0.5 × (1 − risk)`; a tie goes to the lower total price. **Availability and safety beat a small price difference.** Every losing position goes into `dissent[]`.
- Missing agent at a deadline → recorded in `missing_agents[]`, debate continues with the rest, outcome `PARTIAL` if fewer than 2 analysis agents responded.
- Every message is stored in `debate_messages` with the same `trace_id`, so the final answer can be rebuilt from the stored messages alone (test: `rebuild_verdict(trace_id) == stored verdict`).

**Reflection:** after building its ranking, each analysis agent runs: constraint check (dates, budget, capacity, location, amenities), evidence check (every claim has a `source` + `ref`), risk check, and action check (no external action without approval). On failure it revises once. The outcome is stored as a `REFLECTION` message. `AI_REFLECTION=off` disables it so the benchmark can compare.

**Self-improvement:** `ai_feedback` stores every approve/edit/reject with its reason. `eval/propose_version.py` suggests a new config (for example `matcher-v2` weights) → `eval/run_benchmark.py` compares v1 vs v2 vs baseline → a human promotes it via `POST /ai/versions/matcher-v2/promote {approved_by}`; rollback keeps v1. Record one accepted change and one rejected one (insufficient or unreliable feedback).

**Benchmark (`eval/`)**
- `requests.json`: 50 requests across ≥ 4 purposes (business, family, couple, budget/student, group, pet owner), all against pool `seed-v1`.
- `label_tool.py`: for each request, shows the ~30–40 candidates that pass hard filters, so a labeler picks the top 10 by hand.
- Labels: `labels/labeler_B.json`, `labels/labeler_C.json` (independent) → `labels/adjudicated.json` (D adjudicates); `agreement.py` computes the human agreement ceiling.
- `run_benchmark.py --config baseline|single_agent|debate_no_auditor|debate_full` → precision@10, recall@10, mean rank of the human top pick → `benchmark_runs` + `docs/report/evaluation.md` table (PDF 7.3.1). Baseline = rank by count of matched filters + required amenities, no model.

**Frontend:** `/assistant`: request box → live debate view over WebSocket showing the plan, which agents have published, each agent's top picks, the disagreement score, challenges, answers, votes, verdict, dissent, missing agents and timeouts (**not just a spinner**). Then Approve / Edit (pick another) / Reject with reason. Approve takes the guest to the booking form prefilled. **The AI never books.**

**DoD**
- [ ] **Mandatory #3:** `tests/e2e/test_three_debates.py` starts 3 debates at once (different guests, cities, dates) → each `ai.results` references its own trace and property pool; no chair consumes another trace's messages (assert every `debate_messages` doc's `task_id` matches its `trace_id`). Explain the key/partition strategy in `docs/report/evaluation.md`.
- [ ] **Mandatory #5:** with `debug.delay_agent="risk", delay_ms=120000`, the chair times out at `AI_ROUND0_TIMEOUT_S`, records `missing_agents:["risk"]`, finishes with a dissent/limitation note, and reports the latency and quality effect.
- [ ] `debug.invalid_agent="matcher"` → the harness rejects the output (`REJECTED_OUTPUT` stored, shown in UI) and continues safely.
- [ ] Human approval is required before a result is marked approved. `harness/safety.py` test: agents cannot call booking or messaging endpoints.
- [ ] Benchmark scripts run end to end on 5 sample labeled requests (the full labels come in Phase 7).

**Evidence:** full stored debate for one request, the three concurrent traces, the timeout case, the invalid-output case, before/after metrics for one self-improvement change.

---

### Phase 6: Analytics, observability, performance (Person A, Oct 28–Nov 15)

**Owns:** `services/analytics/`, `frontend/src/features/dashboards/`, `perf/`, `docs/api/analytics.md`, `docs/report/performance.md`, `evidence/platform/`.
**Inputs:** event stream (real or `make event`), seed data, all Mongo collections (read-only for other owners' data).

**Build**
- [ ] `analytics-worker` (group `analytics-worker`) subscribes to **all** topics (including `dlq.events`) → `event_log` (dedupe by `event_id`).
- [ ] Analytics endpoints (8.4) built from MySQL + `event_log` + `traces` + AI collections. Consumer lag via the aiokafka admin client (end offset − committed offset per group/partition).
- [ ] Dashboards (PDF Section 8), all from live data with Recharts:
  - **Guest:** bookings over 30 days, reservation-status summary, saved-property activity, average match score, recommendation approvals.
  - **Host:** views → saves → requests → confirmed funnel, occupancy rate, average nightly price, revenue trend, cancellations, rating trend, response time.
  - **Platform:** events by topic, consumer lag per group, throughput, error/retry counts, DLQ messages, rejected-envelope count, average workflow latency.
  - **AI:** agent publication timeline, disagreement size, challenge count, votes, dissent rate, precision@10/recall@10 (from `benchmark_runs`), approval categories.
  - **Trace explorer** `/traces/:traceId`: paste any trace_id → ordered timeline of every event, service step, latency and error. **The demo depends on this.**
- [ ] JMeter plans in `perf/jmeter/` for the 6 PDF experiments (owners supply the scenario, A builds and runs): property search (concurrency 10/50/100/200), booking end to end, AI debate timings, Kafka scaling (1 vs 3 booking-worker), DB indexing (with vs without `idx_prop_search`, applied by a migration toggle script), failure recovery.
- [ ] `perf/run.sh <experiment>` reproduces each run; results CSV → `perf/results/`; graphs → `perf/graphs/`.

**DoD:** every dashboard shows real seeded and live data; filtering by trace_id works for a booking and for a debate; consumer lag is visible while `booking-worker` is stopped; one full JMeter run per experiment is saved with machine specs.

---

### Phase 7: Integration, evaluation, report (All, Nov 16–22)

- [ ] `tests/e2e/`: the full demo flow (Section 12) as an automated test.
- [ ] **Benchmark labels:** B and C each label all 50 requests independently (≈2 h each with `label_tool.py`); D adjudicates; E runs all 5 configurations and fills the PDF 7.3.1 table; failure analysis where the debate doesn't beat the baseline.
- [ ] **HITL study (PDF 7.3.2):** ≥ 30 recommendations approved/edited/rejected by teammates, with reasons, so the approval rate is real.
- [ ] **Qualitative cases (PDF 7.3.3):** 3 wrong cases traced, 3 fairness-auditor-changed outcomes, 1 deadlock with dissent note.
- [ ] **Fairness tests (PDF 13.7):** adversarial cases (expensive bias, popular-neighbourhood bias, review-count bias, property-type bias, host-history bias) → acceptable/unfair/inconclusive → fix + before/after.
- [ ] **Explainable comparison (PDF 13.6):** change one weight, rerun, show the ranking change.
- [ ] Performance report with graphs, bottlenecks and tradeoffs; it states the demo configuration and why.
- [ ] `docs/contributions.md` (slice → owner → PR links), `docs/original-features.md` (built + evidence), `docs/report/demo-script.md`.
- [ ] Rehearse the **live instructor change request** (PDF 13.12): each owner practices one small change in their slice (for example pet-friendly filter → B; new cancellation rule → C; minimum host rating → E), naming the affected service, event contract, migration, cache and dashboard.

**Nov 23–24:** two full dry runs from a fresh clone on the demo laptop; fix only blockers. **Nov 25:** submit.

---

## 11. Requirement → owner traceability

| PDF section | Requirement | Owner | Proof |
|---|---|---|---|
| 3.1 | 3 tiers, API/worker separation, model + DAL | A (structure), all | architecture.md, service layout |
| 3.2 | schemas, scripts, indexes, samples, justification | A | db/, architecture.md |
| 4 | core entities | A (schema), owners (APIs) | 001_schema.sql, 001_init.js |
| 5.1 / 5.2 | guest + host UI features | B, C, D, A (dashboards), E (assistant) | live demo |
| 6 | all REST endpoints | each owner | docs/api/*.md |
| 6.1 | topics, consumer groups, async workflow, retries, recovery | A (lib), C (booking flow) | tests, Kafka UI |
| 6.2 | shared envelope, validation, DLQ, rejected count | A | shared tests, platform dashboard |
| 7.1–7.2 | AI agents, debate over Kafka | E | debate_messages, live UI |
| 7.3 | 50-request benchmark, HITL, qualitative | E (lead), B, C, D (labels) | evaluation.md |
| 7.4 | FastAPI agent service, WS stream, approval | E | live UI |
| 7.5 | harness, planning, reflection, self-improvement | E | traces, versions |
| 8 | 4 dashboards + trace filter | A | live UI |
| 9 | performance experiments | A (lead), each owner | performance.md |
| 10 | errors, idempotency, retries, DLQ, double booking, state history, failure tests | A (lib), C | tests |
| 13.1 | concurrent double booking (**mandatory**) | C | e2e test |
| 13.2 | Kafka failure + recovery (**mandatory**) | C | demo script |
| 13.3 | availability conflict resolution | B | test + ADR |
| 13.4 | real-time booking state | D (+ C events) | two-browser demo |
| 13.5 | visible AI disagreement | E | debate UI |
| 13.6 | explainable comparison | E | evaluation.md |
| 13.7 | human-designed fairness test | E (+ Phase 7) | evaluation.md |
| 13.8 | search strategy tradeoff | B | perf + ADR |
| 13.9 | Redis invalidation (**mandatory**) | B | test + perf |
| 13.10 | agent timeout (**mandatory**) | E | test + demo |
| 13.11 | 3 concurrent debates (**mandatory**) | E | e2e test |
| 13.12 | live change request | all | rehearsal |
| 13.13 | reproducible evidence | all | evidence/, scripts |
| 13.14 | 3 original features | all | original-features.md |

---

## 12. Demo script (target ~15 minutes, PDF Section 11)

1. Architecture slide (3.1) and Kafka UI with all topics.
2. Guest `guest1` searches "San Jose, 2 nights, 2 guests, < $250, parking + kitchen, rating ≥ 4.5": show `X-Cache: MISS` → `HIT`.
3. Guest opens the AI assistant with the same request → the live debate: round 0 opinions, chair challenges, fairness objection, votes, verdict with dissent → **approve**.
4. Guest requests a booking → PROCESSING → PENDING (live). In a second browser, `guest2` on the same property sees the dates grey out.
5. Host `host1` approves → guest sees CONFIRMED live.
6. Trace explorer: paste the trace_id → the full journey across services and Kafka.
7. **Failure demos:** 20-way concurrent booking (1 winner); stop booking-worker → request → restart → no duplicate; malformed event → DLQ count rises; slow risk agent → timeout + partial result; 3 debates at once.
8. Dashboards (guest, host, platform, AI) and performance graphs.
9. Benchmark table + one qualitative case + one self-improvement before/after.
10. Live instructor change request.

---

## 13. Original features (PDF 13.14): team must decide by Oct 28

These are **placeholders to start the brainstorm**. The PDF requires features the team creates itself, so replace or rewrite them and record the final three, with owners, in `docs/original-features.md`.

| Idea (placeholder) | Possible owner | Uses |
|---|---|---|
| Price-drop alerts for saved properties | B + D | `property.updated` → notification |
| Group-trip shortlist voting with friends | D | messaging + WebSocket |
| Host pricing hint from occupancy analytics | A | analytics + host dashboard |

---

## 14. Prompt template for your AI assistant

**Ready-made prompts per teammate live in [`docs/prompts/`](docs/prompts/README.md)** (Vedant, Sreeram, Poushali, Sanjana). The generic template below is for anyone else or for a new phase.

Give the AI: **the PDF**, **this `main.md`**, and **the repo at the latest `main`** (zip, or point it at the cloned folder). Then paste:

```text
You are helping me build Phase <N> (<phase name>) of our StayShare project. I am Person <letter>.
Read main.md fully first. It is the source of truth and overrides your own preferences.
Rules:
- Only create or edit files inside the folders main.md lists under "Owns" for Phase <N>.
- Do NOT edit protected files (main.md Section 4.2). If you believe one must change, stop and
  tell me exactly what and why; I will open a contract PR.
- Use exactly the topic names, envelope, consumer group names, REST paths, error codes,
  table/collection names, Redis keys, ports, env vars and libraries in main.md.
  Do not add new frameworks or rename anything.
- Use the stayshare_common shared library for Kafka, idempotency, tracing, auth, errors, config.
- Every item in my phase's Definition of Done needs an automated test or a reproducible script.
- Explain each design decision briefly so I can defend it live (PDF 13.15).
First, read the existing repo and list: what already exists for my phase, what is missing,
and the files you will create. Then build in small steps, each one a commit I can review.
```

After each session: `make lint test`, commit, push, and open a small PR (Section 5).

## AWS demo deployment addendum (contract/aws-demo)

The development commands and service contracts above remain unchanged. For a public EC2 demo use the standalone
`deploy/aws/compose.yaml` via `deploy/aws/dc.sh`, with the generated private production environment. It adds a
built React/Nginx frontend, preserves all REST/Kafka contracts, disables debug faults, and publishes only the web
port (optional Kafka UI binds to loopback). AI language fallback remains available if optional Ollama is stopped.
See `AWS_DEMO_GUIDE.md` for setup, cost/launch gate, verification and evidence requirements. This contract branch
also adds the browser HTTP UUID fallback and configurable HTTPS/password properties in the existing JMeter plans.
