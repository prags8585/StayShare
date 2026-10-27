# StayShare architecture

Full spec: `main.md` Section 3 (diagram, services and ports, main flows). This page holds the parts the
report needs on their own.

## Tiers

1. **Client:** React + Vite on :5173. Talks only to the gateway (Vite proxies API and WebSocket paths).
2. **Services + Kafka:** Nginx gateway on :8080 routes by path to 8 FastAPI services. Synchronous work is REST;
   async work goes through Kafka (29 topics, 3 partitions each). API services that accept a request are separate
   from the workers that consume events and update the database (booking-worker, analytics-worker, AI agents).
3. **Data:** MySQL (transactions), MongoDB (documents, logs, traces, AI debates), Redis (cache), Ollama (local LLM).

## Why each database (PDF 3.2)

- **MySQL:** users, listings, availability and reservations need ACID transactions, foreign keys, unique
  constraints and row locks (`SELECT … FOR UPDATE`). Those prevent double booking and invalid state changes.
- **MongoDB:** reviews, chat messages, event logs, traces and AI debate transcripts are append-heavy, nested and
  change shape over time. They are read by `trace_id` or `property_id` and need no multi-row transactions.
- **Redis:** hot, disposable reads (search pages, property detail) where a short TTL plus explicit
  invalidation is safe.

Schemas: `db/mysql/001_schema.sql`, `db/mongo/001_init.js`. Sample rows: `db/seed/data/*.json`.

## Reliability building blocks (shared library)

| Concern | Where |
|---|---|
| Envelope validation before publish and after consume | `stayshare_common/envelope.py` |
| Dead-letter topic with reason + original trace | `stayshare_common/kafka.py` (`ConsumerCore`) |
| At-least-once: commit offset after the handler | `stayshare_common/kafka.py` (`run_consumer`) |
| Duplicate skipping (`processed_events`) | `stayshare_common/idempotency.py` |
| HTTP Idempotency-Key replay | `stayshare_common/idempotency.py` (`HttpIdempotency`) |
| One trace id across HTTP, Kafka and Mongo `traces` | `stayshare_common/tracing.py` |
