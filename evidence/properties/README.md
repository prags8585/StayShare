# Evidence: properties, search and cache (Phase 2, PDF 13.13)

Everything here was produced on the team stack (`docker compose up`, seeded), through the gateway on `:8080`.

| File | What it shows |
|---|---|
| `bench_search.py` | The harness. `python evidence/properties/bench_search.py --scale 20000 --requests 600 --concurrency 16` |
| `results.md`, `results.json` | Latency p50/p95/p99 and throughput: cache on/off, Redis down, index on/off, mysql vs mongo |
| `redis-monitor.md` | `redis-cli MONITOR` capture: MISS, HIT, invalidation, MISS with the new price |
| `../../perf/jmeter/search_cache.jmx` | The same experiment as a JMeter plan (`jmeter -n -t perf/jmeter/search_cache.jmx -l perf/results/search.jtl`) |
| `../../docs/decisions/0001-search-strategy.md` | ADR: why `mysql` is the default search strategy, with these numbers |

## Results (20 240 properties, 600 requests, 16 concurrent, 24 distinct queries)

| scenario | p50 ms | p95 ms | p99 ms | req/s |
|---|---|---|---|---|
| mysql, **cache ON** (100 % HIT) | 128.8 | 352.0 | 462.0 | 96.8 |
| mongo, cache ON (100 % HIT) | 132.6 | 374.9 | 553.3 | 94.1 |
| mysql, cache OFF (disabled by config) | 462.6 | 1007.7 | 1257.9 | 30.8 |
| mysql, **Redis stopped** (BYPASS) | 458.5 | 980.1 | 1396.5 | 31.0 |
| mysql, cache OFF, **index off** | 691.2 | 1414.4 | 1766.0 | 21.3 |
| mongo, cache OFF | 424.6 | 861.6 | 1120.2 | 34.2 |

What to say about it, live:

- **Cache:** p50 463 ms -> 129 ms (3.6x faster), throughput 31 -> 97 req/s (3.1x). A HIT is not free (JWT check, two
  Redis round trips, JSON, the per-request trace write), which is why it is 129 ms rather than a few ms.
- **A dead Redis costs nothing extra** (458 ms vs 463 ms cache-off). This needed two fixes found by this benchmark,
  see "Bugs the benchmark found" below.
- **Index:** `idx_prop_search (status, city, nightly_price)` turns a full scan (`type=ALL, rows~18 868`) into a range
  scan (`type=range, rows~1 408`); p50 691 -> 463 ms (-33 %), throughput +45 %. With only the 240 seed rows the
  difference is invisible, so the harness loads 20 000 extra rows (removed afterwards).
- **MySQL vs Mongo:** the same within noise at this size (463 vs 425 ms cache-off). We keep `mysql` as the default
  (one source of truth, no sync lag) and `mongo` as the alternative; a parity test proves both return identical
  results. See the ADR.
- The invisible-index trick (`ALTER INDEX ... INVISIBLE`) switches the index off without dropping it.

## Bugs the benchmark found (and the fix, with tests)

1. **First run: "Redis stopped" p50 = 1135 ms.** Every request paid the 1 s connect timeout of the dead Redis.
   Fix: a 5 s circuit breaker in `services/property/app/cache.py`.
2. **Second run: p99 = 24 960 ms.** When the breaker window ended, 16 concurrent requests all probed the stopped
   container at once; resolving its hostname blocked the thread pool for ~25 s and stalled MySQL and Mongo calls
   too. Fix: half-open breaker, only ONE request probes (`test_half_open_breaker_lets_only_one_request_probe`).
   After the fix p99 = 1.4 s.
3. **Found while reasoning about the outage:** Redis restarts with its snapshot. A price update made while it was
   down could not delete the cached copy, which would then come back. Fix: a `_dirty` flag; the first successful
   contact afterwards bumps `search:ver` and deletes `property:*` before serving anything
   (`test_entries_that_survive_an_outage_are_never_served_stale`).

## Live demo recipe for Mandatory feature #4 (about 2 minutes)

1. Search page, click Search twice: badge goes `X-Cache: MISS` then `HIT`.
2. In a second window as the host, change the nightly price of one of those listings and save.
3. Search again as the guest: `MISS`, with the new price. Then `HIT`.
4. `docker exec airbnb-project-redis-1 redis-cli monitor` (see `redis-monitor.md` for what to expect).
5. `docker compose stop redis`, search again: still works, `X-Cache: BYPASS`. `docker compose start redis`.
