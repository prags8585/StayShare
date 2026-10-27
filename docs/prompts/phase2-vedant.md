# Phase 2 prompt: Vedant (Person B)

Paste everything in the block into your AI tool, opened in the repo folder.

```text
I am Vedant, Person B on the StayShare team. You are helping me build Phase 2 (Users, properties,
search, cache) in this repo.

First read, fully: main.md (source of truth) and docs/Airbnb_Distributed_Systems_Project.pdf.
Then read what Phase 1 already built: shared/stayshare_common/, services/user/, services/property/,
db/mysql/001_schema.sql, db/mongo/001_init.js, db/seed/, frontend/src/shared/, frontend/src/app/router.tsx,
frontend/src/features/users/ and frontend/src/features/properties/.

Rules (from main.md Section 0 and 4.2):
- Only edit files in: services/user/, services/property/, frontend/src/features/users/,
  frontend/src/features/properties/, docs/api/users.md, docs/api/properties.md, evidence/properties/,
  perf/jmeter/search_*.jmx. You may ADD new files in db/mysql/migrations/ and docs/decisions/.
- Never edit protected files (shared/, docker-compose.yml, gateway/, Makefile, db/mysql/001_schema.sql,
  db/mongo/001_init.js, frontend/src/app/, frontend/src/shared/, .github/). If one must change, stop and
  tell me exactly what and why.
- Use exactly the names in main.md: REST paths (8.4), error codes (8.2), topics and payload fields (6.3),
  consumer group names, tables, collections, Redis keys (7.4).
- Use stayshare_common for everything shared: create_service_app, ApiError, require_role,
  EventProducer/make_event, run_consumer, MySQLIdempotency, trace_step, get_redis, etc.
- Keep the existing working /auth/login and its tests passing.

Build everything in main.md "Phase 2, Person B", including:
- user-service: guest + host CRUD, publish user.created/updated, consumer group user-counters.
- property-service: CRUD with optimistic locking, search with every filter (including date availability),
  two search strategies (mysql vs mongo) with a parity test, Redis cache with search:ver invalidation and
  X-Cache header (Mandatory feature #4), consumers property-search-sync, property-cache-invalidator,
  property-rating-updater, availability blocks with the property row lock + version check (PDF 13.3).
- Frontend pages in features/users and features/properties (replace the placeholders).
- docs/api/users.md and docs/api/properties.md (Deliverable A).

Work in small steps. Before writing code, list: what already exists, what is missing, and the files you will
create. After each step: run `make lint test` (and `make up` + a curl through http://localhost:8080 for API
changes), then give me a commit message. Every item in Phase 2's Definition of Done needs an automated test.
Explain your design decisions briefly so I can defend them live (PDF 13.15).
```
