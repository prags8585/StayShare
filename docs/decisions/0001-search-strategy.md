# ADR 0001: Search strategy (`mysql` default, `mongo` alternative) and cache design

Status: accepted (Phase 2, owner B). Evidence: `evidence/properties/`.

## Context

`POST /properties/search` must support every filter of PDF 5.1 (city, dates, guests, price, type, amenities,
rating, text) and the PDF asks us to justify our choice of storage. main.md 7.2 already keeps a denormalised copy of
each property in Mongo `property_search`, so two strategies are possible:

| | `strategy=mysql` | `strategy=mongo` |
|---|---|---|
| Source | `properties` + `property_amenities` (the source of truth) | `property_search` (a copy kept by the `property-search-sync` consumer) |
| Amenities "must have all" | `IN (... GROUP BY ... HAVING COUNT(DISTINCT) = n)` | `$all` on an array |
| Dates | `NOT EXISTS` over `reservations` and `availability_blocks` | MySQL gives the taken ids, Mongo applies `$nin` |
| Freshness | immediate | eventual (Kafka lag, about 0.1 to 0.5 s warm) |

Availability can never come from Mongo alone: reservations and blocks are transactional data that live in MySQL.

## Measurements (20 240 properties, 16 concurrent, cache off)

| | p50 | p95 | req/s |
|---|---|---|---|
| mysql, index on | 463 ms | 1008 ms | 30.8 |
| mysql, index off | 691 ms | 1414 ms | 21.3 |
| mongo | 425 ms | 862 ms | 34.2 |

With the cache on, both strategies are the same (about 130 ms), because the cache hides the engine.

## Decision

1. **Default `mysql`.** One source of truth, results are correct the instant a write commits, and the composite
   index `idx_prop_search (status, city, nightly_price)` gives a range scan instead of a full scan (-33 % p50).
   Mongo is not meaningfully faster at this size (within 10 %, within noise).
2. **Keep `mongo` selectable.** It is the denormalised read model the course expects, it would scale reads
   independently of the transactional database, and a parity test (`test_search.py`, 15 queries including dates and
   pagination) proves that on the same data both return identical ids, order, totals and fields. Same sort order is
   guaranteed by ending every ORDER BY with `property_id`; text search is a case-insensitive substring on title and
   neighbourhood in both (MySQL FULLTEXT would not match Mongo's behaviour, so it is not used).
3. **Redis in front of both**, as designed in main.md 7.4. Key `search:v{ver}:{sha1(normalised query)}`, TTL 120 s,
   invalidated by `INCR search:ver` after every committed write (create, update, delete, availability, and via
   Kafka: bookings and reviews). The query is normalised (sorted lists, lower-cased city and text) so equal queries
   share one entry, and the strategy is part of the key so benchmarks never mix engines.

## Consistency rules we chose (and why)

- **Commit first, invalidate second.** The reader reads `search:ver` *before* the database and stores its page under
  that old version, so a page computed from old data can only land on a dead key.
- **The cache never fails a request.** Redis down means `X-Cache: BYPASS`, a half-open circuit breaker keeps the
  cost at one failed attempt per 5 s, and a missed invalidation is repaired on first contact
  (`property:*` flushed, `search:ver` bumped).
- **Rating updates do not bump `version`.** `property-rating-updater` writes `rating`/`review_count` without
  touching the optimistic-lock `version`, otherwise every new review would make a host's open edit form fail with
  `VERSION_CONFLICT`.

## Consequences

- A property created through the API is visible to `strategy=mongo` only after the consumer ran. Acceptable
  because the default strategy is immediate and the UI uses it.
- Consumers run inside the API process (compose has no separate worker for property-service and `docker-compose.yml`
  is protected). Running 2 replicas is safe: consumer groups split partitions and every handler is idempotent.
- Cache hit latency (about 130 ms here) is dominated by per-request overhead, not Redis: JWT check, two Redis round
  trips and the trace write to Mongo done by `TraceMiddleware` for every request.
