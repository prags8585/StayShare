# Analytics service (Deliverable A, owner A)

Gateway prefixes `/events`, `/analytics` → `analytics-service:8007`. Reads MySQL (properties, reservations,
saved_properties, hosts, guests) and Mongo (event_log, traces, dlq_messages, reviews, messages, ai_tasks,
debate_messages, benchmark_runs); its only write is Kafka. `analytics-worker` (group `analytics-worker`) stores every
event from every topic in Mongo `event_log` (deduplicated by `event_id`).

| Endpoint | Who | Returns |
|---|---|---|
| `POST /events/ingest` `{event_type, entity?, payload}` | logged in | `202 {event_id, trace_id}`; publishes `property.viewed` (`payload.property_id`, `source` = search\|detail\|ai; `guest_id` is taken from the token, never the client) or `ui.metrics` (`metric`, numeric `value`, `context{}`). Anything else `400` |
| `GET /analytics/properties/top?metric=views\|bookings\|saves&days=30&limit=10` | logged in | `[{property_id, count, title, city, nightly_price}]` (views from event_log, bookings from reservations, saves from saved_properties) |
| `GET /analytics/funnel?host_id=&days=30` | logged in (a host only their own) | `{views, saves, requests, confirmed}` |
| `GET /analytics/geo?days=30` | logged in | per city: `listings, avg_nightly_price, avg_rating, bookings, views` |
| `GET /analytics/host/dashboard?host_id=&days=30` | the host | `occupancy{last_30_days, next_30_days}{booked_nights, available_nights, rate}`, `avg_nightly_price`, `revenue_trend[]`, `cancellations[]` (host vs guest), `rating_trend[]`, `response{rate, profile_minutes, measured_minutes}` (measured from Messages), `funnel`, `properties[]` |
| `GET /analytics/guest/dashboard?guest_id=` | the guest | `bookings_30_days[]` (daily), `status_summary{}`, `saved{count, saves_last_30_days, recent[]}`, `ai{recommendations, avg_match_score, approvals{}}` |
| `GET /analytics/platform` | logged in | `events_by_topic[]` (+ `_24h`), `consumer_lag[]{group, state, active, members, lag, partitions[]}`, `active_lag_total`, `throughput_per_minute[]` (60 min), `errors_and_retries[]` (trace steps, 7 days), `dlq{total, by_reason, recent[]}`, `rejected_envelopes`, `workflow_latency_s{booking_requested_to_pending, ai_request_to_result}`, `notification_latency_ms` |
| `GET /analytics/ai?limit=200` | logged in | `outcomes`, `status_counts`, `agent_timeline_s{opinion:<agent>, challenge, vote, verdict, explanation}`, `disagreement`, `challenges`, `votes`, `dissent_rate`, `missing_agents`, `approvals`, `parser_methods`, `benchmarks[]` (latest per configuration/labels/versions), `recent[]` |
| `GET /analytics/traces?limit=30&kind=booking` | logged in | extra: recent traces for the explorer (`kind` = event-type prefix) |
| `GET /analytics/traces/{trace_id}` | logged in | every `event_log` + `traces` + `dlq_messages` entry of the trace, ordered, with `t_ms`; `duration_ms` (the request), `span_ms`, `replayed_steps`, `services[]`, `errors`, `ai_task` |

Errors: standard body; `401` no token, `403` someone else's dashboard, `404` unknown host/guest/trace, `400` bad
ingest, `503` Kafka down on ingest. Latency summaries are `{n, p50, p95, p99, mean}`.

**Consumer lag** = end offset − committed offset per partition (aiokafka admin client, cached 5 s). A group is
`active` when its state is `Stable`. Groups left by restarted containers (`notification-service-<old host>`,
`ai-service-stream-<old host>`) are `Empty`; their "lag" is not a backlog and the dashboard lists them separately.
aiokafka 0.12 cannot decode Kafka 3.8's describe reply for some empty groups, so groups are described one by one and
an undecodable one is reported as `UNKNOWN`.

**Trace replay.** A new consumer group starts at the beginning of each topic, so a restarted notification-service
re-consumes old events and records new trace steps for old traces. Steps more than 60 s after the previous one are
marked `replay` and excluded from `duration_ms`.
