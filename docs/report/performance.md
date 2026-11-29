# Performance and scalability report (Deliverable D, PDF Section 9)

All numbers below were measured on 2026-11-28/29 and every run is reproducible with one command. Raw results:
`perf/results/*.csv|json` (each JSON includes the machine spec and settings); graphs: `perf/graphs/*.svg`.

**Machine:** Apple M4, 10 cores, 16 GB; Docker Desktop with 10 CPUs and 12.5 GB; everything (23 containers + Ollama +
JMeter) on the same laptop. **Load tool:** Apache JMeter 5.6.3 in CLI mode (`perf/jmeter/*.jmx`); where JMeter cannot
express the scenario (spreading bookings over partitions, killing a consumer) the team's Python harnesses drive the
same gateway. **Dataset:** the seed (240 properties, 969 reservations, 716 reviews) plus 20,000 synthetic properties
for the search experiments (20,240 listings; removed afterwards).

```bash
perf/run.sh search index booking kafka recovery     # PDF Section 9 experiments (~15 min)
perf/run.sh ai --users 100 --duration 180           # presentation slide 5 (needs the LLM, ~20 min)
```

## 1. Property search under increasing concurrency (`search_concurrency.csv`)

JMeter, 2,000 requests per point, 24 realistic queries (`perf/jmeter/search_queries.txt`), through the gateway.

| users | cache | throughput (req/s) | avg ms | p50 | p95 | p99 | errors |
|---|---|---|---|---|---|---|---|
| 10 | on | 985 | 6.7 | 7 | 10 | 12 | 0% |
| 50 | on | 954 | 8.8 | 8 | 15 | 18 | 0% |
| 100 | on | 402* | 2.7 | 2 | 7 | 10 | 0% |
| 200 | on | 201* | 3.1 | 2 | 6 | 17 | 0% |
| 10 | off | 141 | 66.7 | 64 | 112 | 143 | 0% |
| 50 | off | 139 | 309 | 302 | 510 | 626 | 0% |
| 100 | off | 139 | 480 | 496 | 826 | 1,014 | 0% |
| 200 | off | 136 | 481 | 468 | 871 | 991 | 0% |

**Reading:** with the Redis cache the search is served in ~2-8 ms at every load; without it MySQL saturates at
~140 req/s and latency grows with the queue (p95 112 → 871 ms) while throughput stays flat: the classic saturation
curve. *With the cache on at 100 and 200 users the throughput figure is limited by the test itself (a fixed 2,000
requests and a 5-10 s ramp-up), not by the server: latency shows no saturation. A longer run would be needed to find
the cached ceiling.* Graphs: `search_throughput_rps.svg`, `search_p95_ms.svg`.

## 2. Database indexing (`db_indexing.csv`)

Cache off, 50 users, 2,000 requests; the index is switched with `ALTER INDEX idx_prop_search INVISIBLE` (nothing is
dropped).

| idx_prop_search | MySQL plan | throughput | avg ms | p50 | p95 | p99 |
|---|---|---|---|---|---|---|
| on | range scan, ~1,408 rows | 112 req/s | 402 | 388 | 674 | 803 |
| off | full scan, ~21,638 rows | 100 req/s | 446 | 439 | 727 | 872 |

The index reads 15x fewer rows and cuts latency ~11% and lifts throughput ~13% here. The gain is smaller than the
row count suggests because the search also joins amenities, checks availability and builds the response, and on this
machine the 21k-row table fits in the buffer pool. (The team's earlier run on a slower machine measured a 33% gain.)

## 3. Booking request end to end (`booking_e2e.csv`)

JMeter, 16 users × 25 requests = 400 booking requests for one property (distinct dates), through the gateway.

| measure | p50 | p95 | p99 |
|---|---|---|---|
| HTTP 202 acknowledgement (API validates, publishes `booking.requested`) | 22 ms | 48 ms | 64 ms |
| request → decision (API publish → Kafka → booking-worker → MySQL → `booking.pending`) | 1,698 ms | 2,714 ms | 2,744 ms |

Throughput 179 req/s at the API, 0 errors, all 400 decided and stored. The decision time is dominated by queueing:
every request is for the **same property**, so they share one partition (key = property_id) and one row lock and are
decided one after another; that is the price of guaranteed no-double-booking for a hot listing. Graph:
`booking_e2e.svg`.

## 4. Kafka scaling: one vs three consumers (`kafka_scaling.csv`)

`evidence/bookings/bench_booking.py`: 300 requests over 30 properties (spread over the 3 partitions), 32 concurrent.

| booking-worker replicas | reservations/s | drain time | API → DB p50 / p95 |
|---|---|---|---|
| 1 | 104.5 | 2.9 s | 1,286 / 1,715 ms |
| 3 | 98.1 | 3.1 s | 1,026 / 2,391 ms |

**No gain at this load on this machine:** 300 requests drain in ~3 s with one worker, so the worker is not the
bottleneck (the API, MySQL and the shared CPU are). The p50 improves with three consumers (more partitions processed
in parallel) but p95 gets worse (three processes compete for the same CPU and the same MySQL row locks). The team's
earlier run on a slower machine measured 16 → 24 rows/s. Scaling consumers helps when the consumer is the bottleneck;
the measurement says it is not here. Graph: `kafka_scaling.svg`.

## 5. Failure recovery (`failure_recovery.csv`)

booking-worker stopped; 50 booking requests sent (each acknowledged with 202 and queued in Kafka); 3 malformed events
published; worker restarted.

| measure | result |
|---|---|
| reservations stored while the worker was down | 0 (all 50 waiting in Kafka) |
| time from restart until all 50 were stored | 29.4 s (includes container start and consumer-group rejoin) |
| stored after recovery / lost / duplicates / double bookings | 50 / **0** / **0** / **0** |
| dead-letter entries added | 6 (3 malformed events, rejected by both booking-worker and analytics-worker) |

The crash-after-commit case (worker dies between the MySQL commit and the offset commit) is covered by
`tests/e2e/test_booking_crash_recovery.py` and `scripts/demo_consumer_crash.sh`: one reservation, the lost
`booking.pending` re-published from `processed_events`.

## 6. AI debate (`eval/results/timings-hitl-1.json`, `tests/e2e/test_ai_approval.py`)

35 real debates, 3 at a time, local `qwen3:4b`:

| milestone (from the request) | p50 | p95 |
|---|---|---|
| first agent opinion | 12.8 s | 26.5 s |
| challenges published | 13.0 s | 27.3 s |
| verdict | 13.0 s | 27.8 s |
| result ready (after the explanation) | 29.1 s | 50.5 s |
| WebSocket delivery (event → browser frame) | 3 ms | max 7 ms |

The debate itself (first opinion → verdict) takes ~0.2 s at p50; the time is the LLM (request parsing, explanation).

## 7. Presentation slide 5: B / B+S / B+S+K / B+S+K+R at 100 users (`ai_configs_100u.csv`)

Workload: AI travel recommendations (`perf/jmeter/ai_requests.tsv`: 150 requests, 96 distinct texts, the rest
paraphrases or exact repeats, as real guests ask). JMeter, **100 simultaneous users** (closed loop), 180 s per setup,
10 s ramp-up, client gives up after 120 s. Each setup starts with an empty semantic cache and only after the LLM has
been idle for 15 s. One local Ollama on the same laptop serves every model call.

| setup | what it adds | requests | completed /min | ...with an LLM-written explanation /min | p50 / p95 of completed | timed out | parse: cache / LLM / fallback | LLM calls per completed | cost units per completed |
|---|---|---|---|---|---|---|---|---|---|
| **B** | sync `/ai/recommend`, frontier model (qwen3:8b) | 400 | 133.3 | **0.0** | 55.1 / 56.1 s | 0% | 0% / 2% / **98%** | 2.0 | 20.0 |
| **B+S** | + semantic cache | 410 | 136.7 | **0.0** | 55.1 / 55.3 s | 0% | 11% / 2% / **87%** | 1.9 | 18.9 |
| **B+S+K** | + Kafka agents (3 parser / 3 explainer replicas) | 299 | 8.3 | 1.0 | 78.9 / 100.9 s | 92% | 22% / 78% / 0% | 2.2 | 22.0 |
| **B+S+K+R** | + model routing (small qwen3:4b / frontier qwen3:8b) | 294 | **24.7** | **8.7** | 83.1 / 106.7 s | 74% | 54% / 44% / 2% | 1.1 | **4.3** |

Graphs: `ai_throughput.svg`, `ai_latency.svg`, `ai_errors.svg`, `ai_fallback.svg`, `ai_llm_cost.svg`.

**Reading, honestly:**

* **100 users is far beyond what one local LLM can serve.** Alone, one recommendation needs two qwen3:8b calls,
  ~26 s (measured with 2 users). At 100 users every setup is saturated; the question is how each one behaves.
* **B and B+S look fastest but are not.** They "complete" every request in ~55 s only because each LLM call times
  out (~27 s each, 793 of 800 calls in B) and the system then falls back to the regex parse and the template
  explanation. The answer is still correct (the debate is deterministic), but no guest got an LLM-written
  explanation. The cache barely helps here (11% of parses) because the queue in front of the model is the problem,
  not the number of distinct requests.
* **Kafka (B+S+K) turns overload into a queue.** The model is no longer hit by 100 calls at once: parse fallback
  drops from 87% to 0%, but the queue is longer than the 120 s client wait, so 92% of requests time out. A first run
  (`ai_configs_run1.csv`) showed a real design flaw here: agents kept working on requests that had already timed
  out, so the next setup got **0** completions. Fix: **load shedding**: every agent first checks the task and skips
  it if it is already finished or timed out (`agents/base.py: stale`); the numbers above are after the fix.
* **Routing (B+S+K+R) is the clear win among the Kafka setups:** 3× the completed throughput (8.3 → 24.7 /min),
  8.7× the LLM-explained throughput (1.0 → 8.7 /min), half the model calls per result (2.2 → 1.1) and **81% lower
  cost per result** (22.0 → 4.3 units). The small model answers faster, so the queue drains faster and the cache
  fills sooner (54% parse hits).
* **What it would take to serve 100 users with full LLM quality:** more model capacity (a hosted model or several
  GPU workers), which the Kafka design already supports by adding parser / explainer replicas. On one laptop the
  honest recommendation is B+S+K+R with load shedding; B's fallback keeps answers correct but drops the LLM part.

### Slide 6: semantic cache and model routing (same runs + `eval/results/model_quality.json`)

| measure | value | from |
|---|---|---|
| semantic-cache hit rate (parse) | 11% (B+S), 22% (B+S+K), 54% (B+S+K+R) | `ai_perf_events` |
| model-call reduction | 2.2 → 1.1 LLM calls per completed result (−49%), K → KR | `ai_llm_calls` |
| routing split (B+S+K+R) | 57 small (69%) / 26 frontier (31%) calls | `ai_llm_calls` |
| cost per completed result | 22.0 → 4.3 units (−81%), frontier call = 10, small = 1 | `ai_llm_calls` |
| throughput | 8.3 → 24.7 completed /min (3×) | JMeter |
| latency of completed results | p50 78.9 → 83.1 s: no improvement (both saturated, near the 120 s client limit) | JMeter |
| parse quality, 50 benchmark requests, no load (field accuracy / fully correct / p50) | small 97.3% / 84% / 5.6 s · frontier 97.3% / 84% / 10.1 s · routed 97.3% / 84% / 5.7 s | `eval/model_quality.py` |
| routing on the benchmark | 92% to the small model; cost 86 vs 500 units all-frontier (**−83%**) with no accuracy loss | `eval/model_quality.py` |

The quality test checks the raw LLM parse against the ground truth of `eval/make_requests.py` (city, nights,
guests, budget, amenities, minimum rating). Both models make 8 errors in different places: the small model misreads
the budget in 4 requests ("max $X" without "per night"), the frontier model drops an amenity in 4; both miss the
night count of the "weekend" requests. On these structured requests the small model is as accurate as the frontier
model and twice as fast, which is why routing saves cost here without a quality loss; the router still sends
requests it cannot read with the regex (vague or long ones) to the frontier model.

The cache never reuses an answer for a request with a different city, number of guests, nights, budget, amenities
or property type (entity guard, threshold 0.80, `app/llm/semantic_cache.py`), so a hit cannot give the wrong
constraints.

## Bottlenecks and trade-offs

* **Search:** MySQL under concurrency; the cache removes it for repeated queries (24 distinct queries here: a
  favourable but realistic pattern for popular cities). Invalidation is per write (tested), so speed does not cost
  correctness.
* **Bookings:** deliberately serialised per property (partition key + row lock): correctness over throughput for a
  hot listing; different properties proceed in parallel.
* **Kafka consumers:** adding consumers does not help when they are not the bottleneck (measured).
* **AI:** the LLM. Everything else in the debate is milliseconds. One local model serves ~2 recommendations a
  minute with full LLM quality; beyond that, routing + cache + Kafka + load shedding decide how gracefully it
  degrades (section 7).
* **Restarts:** a restarted notification-service / ai-service-stream joins with a new consumer group and re-reads old
  events (it skips pushing them, but it re-processes them); visible in the trace explorer as "replay" steps.

## Configuration used for the final demonstration

Cache on (TTL 120 s search / 600 s property), `idx_prop_search` visible, one booking-worker (enough for this load,
measured), one replica of every agent; local LLM `qwen3:4b` for the debate (B+S+K+R with routing between
`qwen3:4b` and `qwen3:8b` for the slide-5 comparison). Chosen because each of these was measured
to be at least as good as the alternative on the demo laptop.
