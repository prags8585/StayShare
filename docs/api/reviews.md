# Review service API (Deliverable A, owner D)

Base URL `http://localhost:8080` (gateway), service `:8005`, live docs `http://localhost:8005/docs`.
Gateway prefix `/reviews`. Storage: Mongo `reviews` and `http_idempotency` (written here only); MySQL `reservations`,
`properties`, `guests` are **read only**. Errors use the body of main.md 8.2.

| Endpoint | Who may call | Body | Success |
|---|---|---|---|
| `POST /reviews/create` | the guest of the stay; header **`Idempotency-Key`** required | `reservation_id, rating (1-5), review_text (1-2000)` | `201` Review |
| `POST /reviews/get` | any logged-in user | `review_id` | Review |
| `POST /reviews/byProperty` | any logged-in user | `property_id, page, page_size (1-50, default 10)` | `{items, total, page, page_size, avg_rating}` newest first |
| `POST /reviews/respond` | the host of the property | `review_id, response_text (1-2000)` | Review with the response |
| `POST /reviews/byReservation` (extra) | the guest or the host of that stay | `reservation_id` | Review, `404` if none yet |
| `POST /reviews/byHost` (extra) | the host, for their own id | `host_id, unanswered_only, page, page_size` | paged Review, newest first |

`avg_rating` is computed from the review documents (null when there are none). The `rating` on a property
(`properties.rating`, shown in search) is recomputed by property-service's `property-rating-updater` from `review.created`.

## Rules for `POST /reviews/create`

| Situation | Answer |
|---|---|
| no / bad token | `401` |
| the caller is a host, or a guest who was not on this stay | `403 FORBIDDEN` |
| unknown reservation | `404 NOT_FOUND` |
| reservation is not `CONFIRMED` or `COMPLETED` (pending, declined, cancelled, rejected, expired) | `422 UNPROCESSABLE` |
| check-out is still in the future | `422 UNPROCESSABLE` "You can review a stay after check-out" |
| **the stay already has a review** (any other `Idempotency-Key`) | **`409 DUPLICATE_REQUEST`** |
| **`rating` outside 1-5, not a whole number, or missing; blank or too long text** | **`400 VALIDATION_ERROR`** |
| no `Idempotency-Key` | `400 VALIDATION_ERROR` |
| same key, same body again | the **same** `201` body (a replay) |
| same key, different body | `409 DUPLICATE_REQUEST` |

One review per reservation is enforced by the **unique index on `reservation_id`**, so ten concurrent creates give
one `201` and nine `409`. `review_id` is derived from the reservation id (uuid5), so a retry can never mint a second id.

## Events

`review.created` (key = `property_id`, `idempotency_key = review.created:<review_id>`) is published after the review
is stored; `review.responded` likewise. If Kafka is down the API answers `503` with the review already saved; the client
retries with the **same** key and the review is announced then (a replay publishes again; consumers drop the repeat by
idempotency key). This matters because `property-rating-updater` and the host notification both depend on it.

A host can answer a review once: the same text again is a retry (`200`, event re-published), different text is
`409 DUPLICATE_REQUEST`.

## Example

```
POST /reviews/create   Idempotency-Key: 31ac...    Authorization: Bearer <guest token>
{ "reservation_id": "0151ccb0-...", "rating": 4, "review_text": "Clean, bright and close to everything." }

201 { "review_id": "...", "reservation_id": "0151ccb0-...", "property_id": "...", "guest_id": "...", "host_id": "...",
      "rating": 4, "review_text": "...", "created_datetime": "2026-11-22T16:20:00.120Z",
      "response_text": null, "response_datetime": null, "trace_id": "...", "guest_name": null, "property_title": null }
```

## Tests

`cd services/review && ../../.venv/Scripts/python -m pytest` (15 tests, real MySQL + Mongo): the three DoD rules
(403 / 409 / 400), every reservation status, the check-out rule, replay, 10 concurrent creates, Kafka down then retry,
paging and average, host responses, `byHost` filters.
