# Phase 4 prompt: Poushali (Person D)

Paste everything in the block into your AI tool, opened in the repo folder.

```text
I am Poushali, Person D on the StayShare team. You are helping me build Phase 4 (Messaging, reviews,
real time) in this repo.

First read, fully: main.md (source of truth) and docs/Airbnb_Distributed_Systems_Project.pdf.
Then read what Phase 1 already built: shared/stayshare_common/, services/messaging/, services/review/,
services/notification/, db/mongo/001_init.js, scripts/samples/*.json, frontend/src/shared/ws.ts (the client
side of the WebSocket protocol is already written), frontend/src/features/messaging/, reviews/, realtime/.

Rules (from main.md Section 0 and 4.2):
- Only edit files in: services/messaging/, services/review/, services/notification/,
  frontend/src/features/messaging/, frontend/src/features/reviews/, frontend/src/features/realtime/,
  docs/api/messaging.md, docs/api/reviews.md, docs/api/notifications.md, evidence/realtime/.
- Never edit protected files (shared/, docker-compose.yml, gateway/, Makefile, db/, frontend/src/app/,
  frontend/src/shared/, .github/). If one must change, stop and tell me exactly what and why.
- Use exactly the names in main.md: REST paths (8.4), error codes (8.2), topics/payloads (6.3), the
  WebSocket protocol and channel routing table (8.5), Mongo collections and indexes (7.2).
- Use stayshare_common: create_service_app, run_consumer, EventProducer/make_event, MongoIdempotency,
  MongoHttpIdempotency, ApiError, require_role, decode_token (for the WebSocket token).
- Booking events come from Person C. Until C's worker is merged, test with
  `make event TOPIC=booking.pending` (samples are in scripts/samples/).

Build everything in main.md "Phase 4, Person D", including:
- messaging-service: threads/open (idempotent by pair_key), threads/get, threads/byUser, messages/list,
  messages/send (Idempotency-Key), messages/markRead; publish message.sent.
- review-service: create (read-only check of the reservations table), get, byProperty with avg, respond;
  publish review.created / review.responded.
- notification-service: WebSocket /ws?token=..., channels user:/property:/thread:, consumes the topics in
  8.5 and pushes in the exact frame format; handles reconnects.
- PDF 13.4: two browsers on one property, guest 2 books, guest 1's dates grey out live; measure latency.
- Frontend: inbox + thread pages, review pages, an exported <PropertyReviews propertyId> component for B's
  detail page, <LiveToast> and <LiveBookingBadge> in features/realtime.
- docs/api/messaging.md, reviews.md, notifications.md (Deliverable A).

Work in small steps. Before writing code, list: what already exists, what is missing, and the files you will
create. After each step: run `make lint test` and `make up` + a real check through http://localhost:8080
(and ws://localhost:8080/ws); then give me a commit message. Every item in Phase 4's Definition of Done needs
an automated test. Explain your design decisions briefly so I can defend them live (PDF 13.15).
```
