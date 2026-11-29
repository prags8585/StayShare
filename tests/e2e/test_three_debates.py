"""Mandatory feature #3 (PDF 13.11, 13.14): three concurrent debates with trace isolation.

Three guests start three debates at the same moment for different cities and dates. Every debate must finish with a
result that references its own trace, its own city's properties, and only its own messages; no chair may consume or
act on another debate's messages.

Why it holds (explain live): every ai.* / debate.* message is keyed by trace_id, so one debate's messages always land
on one partition, in order, while different debates spread over the 3 partitions. Each message carries task_id and
trace_id, the chair loads the task by task_id and refuses any message whose trace_id does not match
(TRACE_MISMATCH), and all state lives in that task's own ai_tasks document.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from ai_support import mongo, rebuild, result, start, token, wait_done
from e2e_support import future, require_stack

pytestmark = pytest.mark.integration

REQUESTS = [
    ("guest2@stayshare.dev", "Two nights in San Jose for 2 people under $250 per night with parking and a kitchen",
     future(60), "San Jose"),
    ("guest3@stayshare.dev", "A family trip to San Diego for 4 people, 3 nights, under $400, with a washer",
     future(75), "San Diego"),
    ("guest4@stayshare.dev", "Weekend in Santa Cruz for a couple, rating 4.5 or higher, with wifi", future(90),
     "Santa Cruz"),
]


def test_three_concurrent_debates_stay_isolated():
    require_stack()
    toks = [token(e) for e, *_ in REQUESTS]
    t0 = time.monotonic()
    with ThreadPoolExecutor(3) as ex:  # fire all three at once
        started = list(ex.map(lambda i: start(toks[i], REQUESTS[i][1], REQUESTS[i][2]), range(3)))
    print(f"\nstarted 3 debates in {time.monotonic() - t0:.2f} s")
    tasks = [wait_done(toks[i], started[i]["task_id"]) for i in range(3)]
    print(f"all 3 finished after {time.monotonic() - t0:.1f} s")

    db = mongo()
    traces = [s["trace_id"] for s in started]
    assert len(set(traces)) == 3
    for i, (s, t) in enumerate(zip(started, tasks, strict=True)):
        city = REQUESTS[i][3]
        assert t["status"] == "AWAITING_APPROVAL", t
        r = result(toks[i], s["task_id"])
        assert r["trace_id"] == s["trace_id"] and r["task_id"] == s["task_id"]
        # the result references this request's property pool: every recommended/top-10 property is in its city
        cities = {p["city"] for p in r["properties"].values()}
        assert cities == {city}, (city, cities)
        assert t["parsed_request"]["check_in"] == REQUESTS[i][2]

        msgs = list(db.debate_messages.find({"trace_id": s["trace_id"]}))
        assert msgs and all(m["task_id"] == s["task_id"] for m in msgs), "a message carries another task's id"
        assert not db.debate_messages.count_documents({"task_id": s["task_id"], "trace_id": {"$ne": s["trace_id"]}})
        kinds = {m["kind"] for m in msgs}
        assert {"OPINION", "CHALLENGE", "VOTE", "VERDICT"} <= kinds

        # the key strategy: one trace -> one partition for every ai.* / debate.* topic
        parts = {e["partition"] for e in db.event_log.find(
            {"trace_id": s["trace_id"], "event_type": {"$regex": r"^(ai|debate)\."}}, {"partition": 1})}
        assert len(parts) == 1, f"trace {s['trace_id']} spread over partitions {parts}"

        rb = rebuild(toks[i], s["task_id"])
        assert rb["equal"], rb
        print(f"  {city:<10} trace={s['trace_id']} partition={parts.pop()} outcome={r['outcome']} "
              f"messages={len(msgs)} recommended={r['properties'][r['recommended_property_id']]['title']}")

    # nobody acted on a message from another debate
    assert not db.traces.count_documents({"trace_id": {"$in": traces}, "step": "chair rejected cross-trace message"})
