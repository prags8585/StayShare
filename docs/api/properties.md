# Property service API (Deliverable A, owner B)

Base URL `http://localhost:8080` (gateway), service `:8002`, live docs `http://localhost:8002/docs`.
Gateway prefix `/properties`. Storage: MySQL `properties`, `property_amenities`, `saved_properties`, `availability_blocks`
(writes), `reservations` (reads only); Mongo `property_search`; Redis. All endpoints are `POST` + JSON.
Errors use the body of main.md 8.2. Money is USD with 2 decimals, dates are `YYYY-MM-DD`, **end dates are exclusive**.

| Endpoint | Who may call | Success |
|---|---|---|
| `POST /properties/create` | hosts | `201` Property |
| `POST /properties/get` | any logged-in user | `200` Property + `X-Cache` |
| `POST /properties/update` | the owner host | `200` Property |
| `POST /properties/delete` | the owner host | `200 {"deleted": true}` (status `DELETED`) |
| `POST /properties/search` | any logged-in user | `200` paged PropertySummary + `X-Cache` |
| `POST /properties/save` | guests | `200 {"saved": bool}` |
| `POST /properties/saved` | the guest themself | `200` paged PropertySummary |
| `POST /properties/availability` | `get`: anyone; `block`/`unblock`/`update`: the owner host | `200` |

Amenity vocabulary (anything else is `400`): `wifi, kitchen, parking, washer, dryer, air_conditioning, heating, pool,
hot_tub, gym, pet_friendly, workspace, tv, ev_charger, self_check_in`.
Property types: `APARTMENT, HOUSE, CONDO, CABIN, VILLA, PRIVATE_ROOM`.

## POST /properties/create

Required: `title` (3 to 200), `property_type`, `city`, `capacity` (1 to 50), `nightly_price` (> 0).
Optional: `description`, `address_line`, `neighborhood`, `state`, `country` (default `USA`), `latitude`, `longitude`,
`bedrooms` (default 1), `bathrooms` (default 1.0), `cleaning_fee` (default 0), `amenities[]` (default `[]`).
The owner is the caller. Response `201` is the Property below with `version: 1`, `status: "ACTIVE"`, `rating: null`.
Errors: `400 VALIDATION_ERROR` (price <= 0, unknown amenity or type, bad coordinates...), `401`, `403` (a guest).
Publishes `property.created {property_id, host_id, changed_fields[], nightly_price, status, version}`.

## POST /properties/get

`{"property_id"}`. Response `200`, header `X-Cache: HIT | MISS | BYPASS`:

```json
{
  "property_id": "cc502a89-8a08-440e-a239-5ad5af1f798c", "host_id": "956b8c0c-...", "title": "Charming 1BR Condo in Downtown",
  "description": "A condo in Downtown, San Jose sleeping 5.", "property_type": "CONDO", "address_line": "8775 Oak St",
  "neighborhood": "Downtown", "city": "San Jose", "state": "CA", "country": "USA", "latitude": 37.347755,
  "longitude": -121.872735, "capacity": 5, "bedrooms": 1, "bathrooms": 1.0, "nightly_price": 71.01, "cleaning_fee": 85.0,
  "status": "ACTIVE", "rating": 3.33, "review_count": 3, "version": 1,
  "amenities": ["gym", "kitchen", "tv", "washer", "wifi", "workspace"],
  "host": { "host_id": "956b8c0c-...", "name": "Mateo Rao", "verification_status": "VERIFIED", "response_rate": 88.91,
            "response_time_minutes": 90, "host_since": "2023-06-08" },
  "created_datetime": "2025-01-27T00:00:00", "updated_datetime": "2026-11-17T09:24:02.164000"
}
```

Errors: `404 NOT_FOUND` (unknown or `DELETED`). Cached in Redis for 10 minutes.

## POST /properties/update (optimistic locking)

`{"property_id", "version", <any editable field>}`: `title, description, property_type, address_line, neighborhood,
city, state, country, latitude, longitude, capacity, bedrooms, bathrooms, nightly_price, cleaning_fee, amenities[]`,
and `status` (`ACTIVE` | `INACTIVE`; inactive listings disappear from search for everyone but their host).
`version` is the value the client last read. The SQL is `UPDATE ... SET version = version + 1 WHERE property_id=? AND
version=?`; zero rows means somebody else saved first:

```json
{ "error": { "code": "VERSION_CONFLICT", "message": "The property was changed by someone else; reload and retry",
             "details": { "property_id": "...", "sent_version": 1, "current_version": 2 }, "trace_id": "..." } }
```

Errors: `400` (no field, invalid value), `403 FORBIDDEN` (not the owner), `404`, `409 VERSION_CONFLICT`.
Publishes `property.updated`; the cache is invalidated after the commit. Review-driven `rating`/`review_count`
changes do **not** bump `version`.

## POST /properties/delete

`{"property_id"}` -> status `DELETED`, `version + 1` (the row is kept for reservations). Errors `403`, `404`.
Publishes `property.deleted {property_id, host_id}`.

## POST /properties/search

All fields optional (an empty body lists everything ACTIVE):

| Field | Meaning |
|---|---|
| `city` | exact, case-insensitive |
| `check_in`, `check_out` | both or neither; `check_out > check_in`. Excludes properties with a `PENDING`/`CONFIRMED` reservation or a `BLOCKED` block overlapping the range (`existing.start < new.end AND new.start < existing.end`) |
| `flexible_days` | optional `0..3`, default `0`; requires both dates. Tries the exact window then nearby windows (`-1`, `+1`, ...). Each property appears once at its nearest opening and includes `available_check_in`, `available_check_out`, and `date_shift_days` |
| `guests` | `capacity >= guests` |
| `min_price`, `max_price` | nightly price, inclusive |
| `property_types[]` | any of |
| `amenities[]` | **must have all** |
| `min_rating` | `rating >= x` (unrated properties are excluded) |
| `host_id` | one host's listings. When it is the caller's own id, their `INACTIVE` listings are included too |
| `text` | case-insensitive substring of title or neighbourhood |
| `sort` | `relevance` (rating, review count), `price_asc`, `price_desc`, `rating` (rating, then cheaper first); always ends with `property_id` so ordering is deterministic |
| `page`, `page_size` | default 1 and 20, `page_size <= 50` |
| `strategy` | `mysql` (default, indexed SQL) or `mongo` (`property_search` collection); identical results (parity test) |

```json
POST /properties/search  {"city": "San Jose", "guests": 2, "max_price": 200, "amenities": ["wifi"], "sort": "price_asc", "page_size": 2}
200 X-Cache: MISS
{ "items": [ { "property_id": "cc502a89-...", "host_id": "956b8c0c-...", "title": "Charming 1BR Condo in Downtown",
               "city": "San Jose", "neighborhood": "Downtown", "property_type": "CONDO", "capacity": 5, "bedrooms": 1,
               "nightly_price": 71.01, "rating": 3.33, "review_count": 3,
               "amenities": ["gym", "kitchen", "tv", "washer", "wifi", "workspace"], "status": "ACTIVE" } ],
  "total": 22, "page": 1, "page_size": 2 }
```

Errors: `400 VALIDATION_ERROR` (dates given singly or reversed, `min_price > max_price`, unknown amenity, `page_size > 50`,
unknown `strategy` or `sort`).

### Cache and `X-Cache` (Mandatory feature #4)

| Value | Meaning |
|---|---|
| `MISS` | not in Redis (or just invalidated): read from the database and stored (search 120 s, detail 600 s) |
| `HIT` | served from Redis |
| `BYPASS` | Redis unreachable or caching disabled: read from the database. The request still succeeds |

Keys: `search:ver`, `search:v{ver}:{sha1(normalised query)}`, `property:{id}` (main.md 7.4). Every committed write
(create, update, delete, availability, plus Kafka `booking.pending|approved|declined|cancelled|expired` and
`review.created`) deletes `property:{id}` and increments `search:ver`. See `docs/decisions/0001-search-strategy.md`
and `evidence/properties/` for the design, the measured effect and the monitor capture.

## POST /properties/save, /properties/saved

`save` `{"property_id", "saved": true|false}` (guests; idempotent, a repeat changes nothing and publishes nothing).
`saved` `{"guest_id", "page", "page_size"}` (the guest themself, else `403`) returns the same paged shape as search,
newest save first. Errors: `404` (unknown or deleted property), `403` (a host calling `save`).
Publishes `property.saved {property_id, guest_id, saved}` only when the state changed.

## POST /properties/availability

`{"property_id", "action", ...}`:

| action | extra fields | effect |
|---|---|---|
| `get` | none | `{blocks[], taken_ranges[], block: null}`. `taken_ranges` = PENDING/CONFIRMED reservations (`source: "reservation"`) and BLOCKED blocks (`source: "block"`) that have not ended. Guests see only BLOCKED blocks and **no notes**; the owner sees all |
| `block` | `start_date`, `end_date`, `note?` | creates a BLOCKED block (version 1) |
| `update` | `availability_id`, `version`, `start_date?`, `end_date?`, `note?` | changes a block |
| `unblock` | `availability_id`, `version` | status -> `AVAILABLE` |

```json
POST /properties/availability {"property_id": "...", "action": "block", "start_date": "2034-03-10", "end_date": "2034-03-14", "note": "maintenance"}
200 { "blocks": [ { "availability_id": "...", "property_id": "...", "start_date": "2034-03-10", "end_date": "2034-03-14",
                    "status": "BLOCKED", "source": "HOST", "note": "maintenance", "version": 1 } ],
      "taken_ranges": [ { "check_in": "2034-03-10", "check_out": "2034-03-14", "source": "block" } ],
      "block": { "availability_id": "...", "status": "BLOCKED", "version": 1, "...": "..." } }
```

**Concurrency rule (PDF 13.3).** Every write is one transaction that (1) runs `SELECT ... FROM properties WHERE
property_id=? FOR UPDATE`, the **same row lock the booking worker takes**, so a block and a booking for one property
are serialised; (2) checks the range against PENDING/CONFIRMED reservations and other BLOCKED blocks; (3) writes with
`WHERE availability_id=? AND version=?`.

Errors: `400` (missing dates/id/version, `end_date <= start_date`), `403` (not the owner host), `404`,
`409 DATE_CONFLICT` (the range overlaps a PENDING/CONFIRMED reservation or another block; `check_out` is exclusive, so a
block may start on the day a guest leaves), `409 VERSION_CONFLICT` (stale `version`; with two concurrent updates on the
same version exactly one wins).
Publishes `availability.updated {property_id, availability_id, start_date, end_date, status, version}`.

## Kafka consumers (run inside the service process)

| Group | Topics | What it does | Idempotency |
|---|---|---|---|
| `property-search-sync` | `property.created/updated/deleted` | makes Mongo `property_search` equal to the **current** MySQL row (or deletes it) | copies current state, so replays and reordering are harmless; `processed_events` in Mongo |
| `property-cache-invalidator` | `booking.pending/approved/declined/cancelled/expired`, `review.created` | `DEL property:{id}`, `INCR search:ver`; raises (so Kafka retries, then dead-letters) if Redis is down | naturally idempotent |
| `property-rating-updater` | `review.created` | recomputes `rating`/`review_count` from Mongo `reviews` for that property, re-syncs the Mongo copy, invalidates the cache | recompute from source, so replays give the same result |
