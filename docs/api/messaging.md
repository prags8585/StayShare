# Messaging service API (Deliverable A, owner D)

Base URL `http://localhost:8080` (gateway), service `:8004`, live docs `http://localhost:8004/docs`.
Gateway prefixes `/threads` and `/messages`. Storage: Mongo `message_threads`, `messages` (written here only).
MySQL `properties`, `guests`, `hosts`, `reservations` are **read only** (who may talk to whom, names for the UI).
Errors use the body of main.md 8.2. Every endpoint needs a guest or host token.

| Endpoint | Body | Success |
|---|---|---|
| `POST /threads/open` | `property_id, other_user_id, reservation_id?` | `200` Thread (the same one every time) |
| `POST /threads/get` | `thread_id` | Thread |
| `POST /threads/byUser` | `user_id` (must be yourself), `limit` (1-100, default 50) | `{items: [Thread]}`, newest activity first |
| `POST /messages/list` | `thread_id, before?, limit` (1-50, default 50) | `{items: [Message] oldest first, has_more}` |
| `POST /messages/send` | `thread_id, message_text` (1-2000 chars) + header **`Idempotency-Key`** | `201` Message |
| `POST /messages/markRead` | `thread_id, up_to_message_id` | `{updated: n}` |

`before` is an ISO timestamp: only messages strictly older than it. To page back, pass the `timestamp` of the first
message you already have.

## Rules

- **A conversation is one guest and one host of that property.** `/threads/open` answers `422` if both are guests
  (or both hosts), or if the host is not the property's host; `404` for an unknown property or user; `400` if you
  open one with yourself. With `reservation_id` the reservation must be between these two people for this property.
- **Open is idempotent by `pair_key`** = `<smaller id>:<larger id>:<property_id>` (unique index). The guest and the host
  opening it from either side, or ten clicks at once, land in the same thread. A race on the unique index is caught
  and the existing thread is returned.
- **Only the two participants** can get, list, send or mark read: anyone else gets `403 FORBIDDEN`
  (`404` if the thread does not exist). `byUser` for someone else's id is `403`.
- **Send is idempotent.** `Idempotency-Key` is required (`400` otherwise). It is stored with the sender
  (`<sender>:<key>`, unique index) so two people can never collide. The same key with the same text returns the
  **same message** with `201`; the same key with other text is `409 DUPLICATE_REQUEST`. A blank message is `400`.
- **`message.sent` is published after the message is stored**, with `idempotency_key = message.sent:<message_id>`,
  key = `thread_id`. If Kafka is down the API answers `503` (the message is saved). The client retries with the **same**
  key: nothing is stored twice and the event is published now. A replay always publishes again; consumers drop the
  repeat by its idempotency key (notification-service does, see `notifications.md`).
- `markRead` marks the messages **addressed to you** up to that message as `READ`; your own messages are unaffected.
  It is safe to repeat (`updated: 0`).

## Objects

```json
Thread  { "thread_id", "property_id", "reservation_id": null, "participant_ids": ["<uuid>", "<uuid>"],
          "pair_key", "created_datetime", "last_message_at", "last_message_preview",
          "property_title", "other": {"user_id", "role": "host", "name"}, "unread_count": 2 }
Message { "message_id", "thread_id", "sender_id", "receiver_id", "timestamp", "message_text",
          "delivery_status": "SENT" | "DELIVERED" | "READ", "trace_id" }
```

`property_title`, `other` and `unread_count` are filled in per caller (read-only lookups). `delivery_status` goes
`SENT` -> `READ`; `DELIVERED` is part of the contract but is not used.

## Example

```
POST /messages/send     Idempotency-Key: 5b1c...      Authorization: Bearer <guest token>
{ "thread_id": "e0f3...", "message_text": "Is the flat free in March?" }

201 { "message_id": "9a2d...", "thread_id": "e0f3...", "sender_id": "<guest>", "receiver_id": "<host>",
      "timestamp": "2026-11-22T16:10:03.412Z", "message_text": "Is the flat free in March?",
      "delivery_status": "SENT", "trace_id": "..." }
```

The receiver's open browser gets the frame on `thread:e0f3...` (and `user:<receiver>`) within about 60 ms (median 58 ms)
(`evidence/realtime/results.md`).

## Tests

`cd services/messaging && ../../.venv/Scripts/python -m pytest` (15 tests, real MySQL + Mongo, Kafka replaced by a
recorder): idempotent open (incl. 8 concurrent opens), participants only, replay and 10 concurrent sends with one key
store one message, publish failure then retry, paging, read marks.
