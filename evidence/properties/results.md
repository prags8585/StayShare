Search benchmark: seed (240) + 20000 synthetic properties, 600 requests per row, concurrency 16, through the gateway.

| scenario | p50 ms | p95 ms | p99 ms | mean ms | req/s | X-Cache |
|---|---|---|---|---|---|---|
| mysql | cache ON | idx_prop_search on | 128.8 | 352.0 | 462.0 | 158.6 | 96.8 | {'HIT': 600} |
| mongo | cache ON | idx_prop_search on | 132.6 | 374.9 | 553.3 | 163.9 | 94.1 | {'HIT': 600} |
| mysql | cache DOWN | idx_prop_search on | 458.5 | 980.1 | 1396.5 | 504.3 | 31.0 | {'BYPASS': 600} |
| mysql | cache OFF | idx_prop_search on | 462.6 | 1007.7 | 1257.9 | 515.7 | 30.8 | {'BYPASS': 600} |
| mysql | cache OFF | idx_prop_search OFF | 691.2 | 1414.4 | 1766.0 | 746.4 | 21.3 | {'BYPASS': 600} |
| mongo | cache OFF | idx_prop_search on | 424.6 | 861.6 | 1120.2 | 464.9 | 34.2 | {'BYPASS': 600} |

EXPLAIN (city + price range + ORDER BY price):
- index on: type=range key=idx_prop_search rows~1408
- index OFF: type=ALL key=None rows~18868
