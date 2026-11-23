# User service API (Deliverable A, owner B)

Base URL `http://localhost:8080` (gateway), service `:8001`, live docs `http://localhost:8001/docs`.
Gateway prefixes: `/auth`, `/guests`, `/hosts`. Storage: MySQL `guests`, `hosts`. All endpoints are `POST` with a JSON body
(as in the PDF), except `/health`. Every response carries `X-Trace-Id`. Errors use the standard body of main.md 8.2:

```json
{ "error": { "code": "VALIDATION_ERROR", "message": "Request validation failed", "details": {}, "trace_id": "ec5155dd-..." } }
```

| Endpoint | Who may call | Success |
|---|---|---|
| `POST /auth/login` | anyone | `200` token |
| `POST /guests/create` | anyone (sign-up) | `201` Guest |
| `POST /guests/get` | the guest themself, or any host | `200` Guest |
| `POST /guests/update` | the guest themself | `200` Guest |
| `POST /guests/delete` | the guest themself | `200 {"deleted": true}` (soft delete) |
| `POST /guests/search` | hosts | `200` paged list of Guest |
| `POST /hosts/create` | anyone (sign-up) | `201` Host |
| `POST /hosts/get` | any logged-in user | `200` Host |
| `POST /hosts/update` | the host themself | `200` Host |

## POST /auth/login

Request `{"email": "guest1@stayshare.dev", "password": "password123", "role": "guest" | "host"}`.
Response `200`:

```json
{ "access_token": "eyJhbGciOi...", "actor_id": "guest:10714d51-36c5-4dac-b4d7-e28e271e3ee2", "role": "guest", "expires_in": 28800 }
```

JWT HS256, claims `sub` (= `actor_id`), `role`, `exp` (8 h). Send it as `Authorization: Bearer <token>`.
Errors: `401 UNAUTHENTICATED` for a wrong email, password or role (one message for all three, so accounts cannot be
guessed) and for a soft-deleted guest. `400 VALIDATION_ERROR` for a bad body.

## POST /guests/create

| Field | Rule |
|---|---|
| `first_name`, `last_name` | required, 1 to 80 chars |
| `email` | required, valid address, stored lower-case, unique |
| `password` | required, 8 to 200 chars, stored as a bcrypt hash (never returned) |
| `phone` | optional, 7 to 32 chars of digits, `+()-. ` |
| `location`, `profile_photo_url`, `preferences` | optional (`preferences` is any JSON object) |

Response `201`:

```json
{
  "guest_id": "99f5f7cd-4a40-47b3-b970-d3133e16e426", "first_name": "Ada", "last_name": "Lovelace",
  "email": "ada@example.com", "phone": null, "location": "San Jose", "profile_photo_url": null, "preferences": null,
  "saved_properties_count": 0, "booking_count": 0,
  "profile_created_datetime": "2026-11-17T10:12:26.507000", "updated_datetime": "2026-11-17T10:12:26.507000"
}
```

`saved_properties_count` is computed live from `saved_properties`; `booking_count` is maintained by the `user-counters`
consumer (below). Errors: `400 VALIDATION_ERROR` (with `details.fields[{field, message}]`), `422 UNPROCESSABLE` when
the email is already registered (`details.field = "email"`).
Publishes `user.created {user_id, role: "guest", changed_fields[]}`.

## POST /guests/get, /guests/update, /guests/delete

`get` `{"guest_id"}`. `update` `{"guest_id", <any of first_name, last_name, phone, location, profile_photo_url,
preferences>}`, at least one field. `delete` `{"guest_id"}`: sets `deleted_at`; the account disappears from get/search
and can no longer log in; reservations are kept.
Errors: `401` no/invalid token, `403 FORBIDDEN` (another guest's profile, or a host trying to update/delete),
`404 NOT_FOUND`, `400 VALIDATION_ERROR` (empty update, bad phone).
Publishes `user.updated {user_id, role, changed_fields[]}` (delete publishes `changed_fields: ["deleted_at"]`).

## POST /guests/search (hosts only)

`{"query": "love", "location": "San Jose", "page": 1, "page_size": 20}`, all optional, `page_size <= 50`.
`query` matches first name, last name or email; `location` matches the profile location (substring, case-insensitive).
Response `{"items": [Guest...], "total": 1, "page": 1, "page_size": 20}` ordered by last name, first name.
Errors: `403` for a guest caller, `400` for `page_size > 50`.

## POST /hosts/create, /hosts/get, /hosts/update

`create` `{"name", "email", "password", "phone?", "profile_photo_url?"}` (same rules as guests). A new host starts as
`UNVERIFIED`, `STANDARD`, `response_rate 100`, `response_time_minutes 60`, `host_since` today.
Response `201`:

```json
{ "host_id": "956b8c0c-...", "name": "Mateo Rao", "email": "mateo@example.com", "phone": null, "profile_photo_url": null,
  "verification_status": "VERIFIED", "response_rate": 88.91, "response_time_minutes": 90, "host_since": "2023-06-08",
  "access_level": "STANDARD", "updated_datetime": "2026-11-17T10:12:26.507000" }
```

`update` accepts `name`, `phone`, `profile_photo_url` for the host themself (`403` otherwise). `verification_status`,
`response_rate` and `access_level` are not editable through the API.
Errors as for guests. Publishes `user.created` / `user.updated` with `role: "host"`.

## Kafka

| Direction | Topic | Group | Meaning |
|---|---|---|---|
| publish | `user.created`, `user.updated` | consumed by `analytics-worker` | key = user id; publish happens after the DB commit and never fails the request |
| consume | `booking.pending` | `user-counters` | `guests.booking_count + 1` |
| consume | `booking.declined`, `booking.cancelled`, `booking.expired` | `user-counters` | `guests.booking_count - 1` (never below 0) |
| ignored | `booking.approved` | `user-counters` | the booking was already counted at `booking.pending` |

Idempotency: the counter update and the `processed_events` row are inserted in **one MySQL transaction**
(`INSERT IGNORE` first; 0 rows inserted means "already applied", so the counter is not touched). A redelivered event
therefore changes the counter exactly once, even if two consumers race.
