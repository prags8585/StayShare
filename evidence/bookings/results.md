Booking pipeline: 300 requests, concurrency 32, 30 properties, through the gateway.

| workers | accepted | rows | ack p50/p95/p99 (ms) | API->DB p50/p95/p99 (ms) | drain (s) | rows/s |
|---|---|---|---|---|---|---|
| 1 worker(s) | 300 | 300 | 807.8 / 1266.2 / 1376.9 | 7946.0 / 11126.8 / 11597.3 | 18.25 | 16.4 |
| 3 worker(s) | 300 | 300 | 993.2 / 1586.0 / 1727.2 | 6073.0 / 10169.5 / 10195.8 | 12.32 | 24.4 |
