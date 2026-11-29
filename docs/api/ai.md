# AI agent service (Deliverable A, owner E)

Gateway prefix `/ai` → `ai-service:8008`. Storage: Mongo `ai_tasks`, `ai_plans`, `debate_messages`, `ai_feedback`,
`agent_versions`, `benchmark_runs`. Agents: six containers (`ai-parser`, `ai-matcher`, `ai-risk`, `ai-fairness`,
`ai-explainer`, `ai-chair`), one Kafka consumer group each, **no HTTP between agents**.

| Endpoint | Who | Body | Returns |
|---|---|---|---|
| `POST /ai/requests[?batch=]` | guest | `request_text` (3-2000), `check_in?`, `check_out?`, `debug?` | `202 {task_id, trace_id, status: "QUEUED"}`; `batch` tags the task for a study |
| `GET /ai/mine?status=&limit=` | guest | – | the guest's own tasks, newest first, with result and approval (review page) |
| `GET /ai/tasks/{task_id}` | the guest (hosts: read) | – | task: `status`, `plan`, `agents_published[]`, `round`, `missing_agents[]`, `parsed_request`, `disagreement`, `approval` |
| `GET /ai/tasks?trace_id=` | same | – | the same task looked up by trace |
| `GET /ai/results/{task_id}` | same | – | the `ai.results` payload + `approval`, `trace_id`; `409` before the debate finished |
| `POST /ai/tasks/{task_id}/approve` | the guest | `edited_property_id?`, `reason?` | `{decision: "APPROVED" \| "EDITED"}` (EDITED when another top-10 home is picked) |
| `POST /ai/tasks/{task_id}/reject` | the guest | `reason` (3-500) | `{decision: "REJECTED"}` |
| `GET /ai/tasks/{task_id}/rebuild` | same | – | extra: recompute the verdict from the stored messages: `{stored, rebuilt, equal}` |
| `GET /ai/versions` | logged in | – | every agent version with status ACTIVE / CANDIDATE / RETIRED |
| `POST /ai/versions/{v}/promote` · `/rollback` | logged in | `approved_by`, `reason?` | the human gate for self-improvement |
| `WS /ai/tasks/{task_id}/stream?token=<jwt>` | the guest | – | live frames, see below |
| `GET /ai/stream/stats` | – | – | frames pushed, Kafka events seen, open tasks |
| `POST /ai/recommend?mode=B\|S\|SR` | guest | same as `/ai/requests` (+ `perf.tag?`) | `200` the full result **synchronously** in one HTTP call (no Kafka): the slide-5 baseline. `B` frontier model, no cache; `S` + semantic cache; `SR` + cache + model routing. Body adds `parse` / `explain` meta (cache hit, model, tier) |

`perf` on `POST /ai/requests` (`{semantic_cache, routing, tag}`) turns on the same cache / routing in the Kafka
pipeline (slide-5 modes K and KR). Every LLM call is recorded in Mongo `ai_llm_calls {model, purpose, ms, ok, tag}`
and every parse / explanation done under a tag in `ai_perf_events {stage, source: cache|llm|fallback, tag}`; the
slide 5-6 numbers are computed from these two collections. Agents skip work for a task that is already finished or
timed out (load shedding, `agents/base.py: stale`).

When no home meets every requirement, the result (or the FAILED task) carries `coach[]`: Travel Coach suggestions
`{kind: dates|city|budget|amenity|rating, text, change{}, matches}` where `matches` is how many homes would then fit.

`debug` (only when `DEBUG_FAULTS=true`, else `400`): `{delay_agent, delay_ms}` publishes that agent's round-0 opinion
late; `{invalid_agent}` makes it publish a malformed opinion; `reflection_off`; `no_llm`.

Errors use the standard body. `401` no/invalid token, `403` another guest's task or a host creating a request,
`404` unknown task, `409 INVALID_TRANSITION` approving a task that is not `AWAITING_APPROVAL` (or approving twice),
`400 VALIDATION_ERROR` bad dates, `edited_property_id` not in the top 10, debug while faults are off,
`503 SERVICE_UNAVAILABLE` Kafka down.

## Example

```http
POST /ai/requests
{"request_text": "I need a two-night stay in San Jose for two people, under $250 per night, with parking and a kitchen, rating 4.5+",
 "check_in": "2026-12-11"}
202 {"task_id": "d9308046-...", "trace_id": "a8276bd7-...", "status": "QUEUED"}

GET /ai/results/d9308046-...
200 {"task_id": "d9308046-...", "outcome": "RESOLVED_BY_RULE", "recommended_property_id": "cc16ab4e-...",
     "top10": ["cc16ab4e-...", "..."], "vote_tally": {"cc16ab4e-...": 1, "a7cd13cb-...": 1, "10cc4604-...": 1},
     "decision_rule": "no majority (votes split 1-1-1): dropped 0 HIGH-risk candidate(s), then highest 0.5 x match + 0.5 x (1 - risk); tie -> lower price",
     "dissent": [{"agent": "matcher", "preferred_property_id": "a7cd13cb-...", "vote": "KEEP", "reason": "best fit: score 0.98, meets every preference"}],
     "missing_agents": [], "rejected_alternative": {"property_id": "a7cd13cb-...", "why_lower": "lower combined score 0.88 vs 0.96"},
     "confidence": 0.333, "reasons": ["matcher: amenities 100%", "..."], "risks": ["no risk signals found by the risk agent"],
     "explanation_text": "We chose the Quiet 2BR Apartment in Rose Garden because it has no risk and a lower nightly price. ...",
     "measured_evidence": [{"role": "recommended", "title": "Quiet 2BR Apartment in Rose Garden", "nightly_price": 150.18, "match_score": 0.92, "risk": 0.0, "...": "..."}],
     "status": "AWAITING_APPROVAL", "properties": {"cc16ab4e-...": {"title": "...", "city": "San Jose", "...": "..."}},
     "check_in": "2026-12-11", "check_out": "2026-12-13", "approval": null}
```

## Stream frames (`WS /ai/tasks/{task_id}/stream`)

`{type, agent?, round?, data, ts, event_id, event_ts}`; `ts - event_ts` = delivery latency.
`type`: `status` (task status / parsed request / reflection), `plan`, `opinion` (round 0), `challenge` (round 1),
`response` + `vote` (round 2), `verdict`, `explanation`, `result`, `timeout`, `rejected_output`.
On connect the server replays everything already stored, then pushes new frames (Kafka group
`ai-service-stream-<hostname>`) and polls the task every 0.5 s for status/plan changes. Close codes: 4401 bad token,
4403 another guest's task, 4404 unknown task.

## Kafka (main.md 6.3, key = `trace_id` for every topic below)

| Topic | Producer | Consumers | Extra payload fields beyond 6.3 |
|---|---|---|---|
| `ai.requests` | ai-service | ai-parser, ai-chair | – |
| `ai.parsed` | ai-parser | ai-matcher, ai-risk, ai-fairness, ai-chair, stream | `agent_versions`, `debug`, `property_pool` (pass-through) |
| `debate.round.0` | matcher, risk, fairness | ai-chair, stream | ranking items carry `nightly_price`; risk adds `risk`, `severity`, `match`; fairness `hidden_gem`; `candidates` |
| `debate.round.1` | ai-chair | analysis agents, stream | `participants`, `missing_agents` |
| `debate.round.2` | analysis agents | ai-chair, stream | – |
| `debate.verdict` | ai-chair | ai-explainer, stream | `confidence, reasons, risks, facts, dropped_high_risk, abstained, inputs{opinion_event_ids, vote_event_ids, excluded, chair_version}` |
| `debate.explanation` | ai-explainer | ai-chair, stream | `method` (llm \| template \| template (llm contradicted facts: ...)) |
| `ai.results` | ai-chair | ai-service stream, notification-service, analytics | `guest_id, properties{}, measured_evidence, check_in, check_out, guests` |
| `ai.approvals` | ai-service | ai-chair, analytics | – |

## Task states

`QUEUED → PLANNING → PARSING → ROUND_0 → ROUND_1 → ROUND_2 → DECIDING → EXPLAINING → AWAITING_APPROVAL →
APPROVED | EDITED | REJECTED`; `FAILED` / `TIMED_OUT` from any earlier state. Every move is a compare-and-set in Mongo.
