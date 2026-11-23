# `redis-cli MONITOR` capture: hit, miss, invalidation

Captured with `docker exec airbnb-project-redis-1 redis-cli monitor` while this script ran through the gateway
(host2 creates a listing, guest2 searches it by `host_id` + text). Only property-service keys are shown.

| # | Request | `X-Cache` |
|---|---|---|
| 0 | host creates the listing | n/a |
| 1 | guest searches (cold) | **MISS** |
| 2 | guest searches again | **HIT** |
| 3 | host updates price 100 -> 150 | n/a |
| 4 | guest searches again | **MISS**, shows the new price |
| 5 | guest searches again | **HIT** |

```
# 0. create: the listing is new, so every cached search page is stale -> bump the version
"DEL"  "property:d55d1053-51fa-4033-8abc-d9acdde2061d"
"INCRBY" "search:ver" "1"                                        # search:ver -> 451

# 1. cold search = MISS: read the version FIRST, look up the key, miss, query the DB, store under v451
"GET"  "search:ver"
"GET"  "search:v451:4e0a0a7c9cf4d32eab42882bb194aceecce0b1d8"
"SET"  "search:v451:4e0a0a7c9cf4d32eab42882bb194aceecce0b1d8" "{\"items\": [{\"property_id\": \"d55d1053-..."  (EX 120)

# 2. same search = HIT: two GETs, no SET, no database
"GET"  "search:ver"
"GET"  "search:v451:4e0a0a7c9cf4d32eab42882bb194aceecce0b1d8"

# 3. host updates the price (committed in MySQL first, THEN invalidated, in one transaction)
"DEL"  "property:d55d1053-51fa-4033-8abc-d9acdde2061d"
"INCRBY" "search:ver" "1"                                        # search:ver -> 452

# 4. search = MISS: the version moved, so the key is v452 and does not exist; the stale v451 page is unreachable
"GET"  "search:ver"
"GET"  "search:v452:4e0a0a7c9cf4d32eab42882bb194aceecce0b1d8"
"SET"  "search:v452:4e0a0a7c9cf4d32eab42882bb194aceecce0b1d8" "{\"items\": [{\"property_id\": \"d55d1053-..."  (price 150)

# 5. search = HIT on v452
"GET"  "search:ver"
"GET"  "search:v452:4e0a0a7c9cf4d32eab42882bb194aceecce0b1d8"

# cleanup: delete the listing -> invalidate again
"DEL"  "property:d55d1053-51fa-4033-8abc-d9acdde2061d"
"INCRBY" "search:ver" "1"
```

Why a version number instead of deleting search keys: a write cannot know which of the thousands of cached query
pages contain the changed listing. Bumping one integer makes every old page unreachable in O(1); the old keys expire
on their own after 120 s.
