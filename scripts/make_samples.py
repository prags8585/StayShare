"""Writes scripts/samples/<topic>.json: one valid sample per topic (main.md 5.3).

Each file holds {entity_type, entity_id, actor_id, payload}. `make event TOPIC=x` wraps it in a fresh
envelope and publishes it. Ids come from the seed so samples point at real rows.
    python scripts/make_samples.py
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "db" / "seed" / "data"
OUT = Path(__file__).parent / "samples"


def main():
    props = json.loads((SEED / "properties.json").read_text())
    guests = json.loads((SEED / "guests.json").read_text())
    p, g = props[0], guests[0]
    pid, hid, gid = p["property_id"], p["host_id"], g["guest_id"]
    rid = "11111111-1111-4111-8111-111111111111"
    tid = "22222222-2222-4222-8222-222222222222"
    task = "33333333-3333-4333-8333-333333333333"
    ranking = [{"property_id": pid, "score": 0.91, "reasons": ["meets budget", "has kitchen + parking"],
                "evidence": [{"source": "properties", "ref": pid}]}]
    verdict = {"task_id": task, "outcome": "CONSENSUS", "recommended_property_id": pid, "top10": [pid],
               "vote_tally": {pid: 3}, "decision_rule": "majority",
               "dissent": [], "missing_agents": [],
               "rejected_alternative": {"property_id": props[6]["property_id"], "why_lower": "recent complaints"}}
    trans = {"reservation_id": rid, "property_id": pid, "guest_id": gid, "host_id": hid,
             "check_in": "2026-11-20", "check_out": "2026-11-22"}
    G, H = f"guest:{gid}", f"host:{hid}"

    samples = {
        "user.created": ("guest", gid, "system", {"user_id": gid, "role": "guest", "changed_fields": []}),
        "user.updated": ("guest", gid, G, {"user_id": gid, "role": "guest", "changed_fields": ["phone"]}),
        "property.created": ("property", pid, H, {"property_id": pid, "host_id": hid, "changed_fields": [],
                                                  "nightly_price": p["nightly_price"], "status": "ACTIVE",
                                                  "version": 1}),
        "property.updated": ("property", pid, H, {"property_id": pid, "host_id": hid,
                                                  "changed_fields": ["nightly_price"], "nightly_price": 199.0,
                                                  "status": "ACTIVE", "version": 2}),
        "property.deleted": ("property", pid, H, {"property_id": pid, "host_id": hid}),
        "property.saved": ("property", pid, G, {"property_id": pid, "guest_id": gid, "saved": True}),
        "property.viewed": ("property", pid, G, {"property_id": pid, "guest_id": gid, "source": "detail"}),
        "availability.updated": ("availability", tid, H, {"property_id": pid, "availability_id": tid,
                                                          "start_date": "2026-12-01", "end_date": "2026-12-04",
                                                          "status": "BLOCKED", "version": 1}),
        "booking.requested": ("reservation", rid, G, {"reservation_id": rid, "property_id": pid, "guest_id": gid,
                                                      "check_in": "2026-11-20", "check_out": "2026-11-22",
                                                      "guest_count": 2, "guest_message": "Arriving late"}),
        "booking.pending": ("reservation", rid, "service:booking-worker",
                            {**trans, "guest_count": 2, "total_price": 512.4,
                             "hold_expires_at": "2026-11-01T18:00:00.000Z"}),
        "booking.rejected": ("reservation", rid, "service:booking-worker",
                             {"reservation_id": rid, "property_id": pid, "guest_id": gid, "check_in": "2026-11-20",
                              "check_out": "2026-11-22", "reason_code": "DATE_CONFLICT",
                              "message": "Dates are no longer available"}),
        "booking.approved": ("reservation", rid, H, {**trans, "from_status": "PENDING", "to_status": "CONFIRMED"}),
        "booking.declined": ("reservation", rid, H, {**trans, "from_status": "PENDING", "to_status": "DECLINED",
                                                      "reason": "Not available"}),
        "booking.cancelled": ("reservation", rid, G, {**trans, "from_status": "CONFIRMED", "to_status": "CANCELLED",
                                                       "reason": "Plans changed"}),
        "booking.expired": ("reservation", rid, "system", {**trans, "from_status": "PENDING", "to_status": "EXPIRED"}),
        "message.sent": ("message", tid, G, {"message_id": tid, "thread_id": task, "sender_id": G, "receiver_id": H,
                                             "preview": "Hi! Is early check-in possible?",
                                             "sent_at": "2026-11-01T18:00:00.000Z"}),
        "review.created": ("review", tid, G, {"review_id": tid, "reservation_id": rid, "property_id": pid,
                                              "guest_id": gid, "host_id": hid, "rating": 5}),
        "review.responded": ("review", tid, H, {"review_id": tid, "property_id": pid, "host_id": hid}),
        "ai.requests": ("ai_task", task, G, {"task_id": task, "guest_id": gid,
                                             "request_text": "Two nights in San Jose for two people under $250 "
                                                             "per night with parking and a kitchen, rating 4.5+",
                                             "check_in": "2026-11-20", "check_out": "2026-11-22",
                                             "property_pool": "seed-v1",
                                             "agent_versions": {"matcher": "matcher-v1"}}),
        "ai.parsed": ("ai_task", task, "service:ai-parser",
                      {"task_id": task, "parser_method": "llm", "confidence": 0.92,
                       "requirements": {"city": "San Jose", "check_in": "2026-11-20", "check_out": "2026-11-22",
                                        "nights": 2, "guests": 2, "max_nightly_price": 250,
                                        "required_amenities": ["parking", "kitchen"], "min_rating": 4.5,
                                        "property_types": [], "purpose": "couple"}}),
        "debate.round.0": ("ai_task", task, "service:ai-matcher",
                           {"task_id": task, "agent": "matcher", "agent_version": "matcher-v1", "ranking": ranking,
                            "confidence": 0.8, "reflection": {"checks": {"constraints": "pass"}, "outcome": "KEPT"}}),
        "debate.round.1": ("ai_task", task, "service:ai-chair",
                           {"task_id": task, "disagreement": {"metric": "top5_jaccard", "value": 0.55,
                                                              "top1_by_agent": {"matcher": pid}},
                            "challenges": [{"challenge_id": "c1", "to_agent": "fairness", "kind": "FAIRNESS",
                                            "question": "Was a good property ignored?", "about_property_ids": [pid]}]}),
        "debate.round.2": ("ai_task", task, "service:ai-risk",
                           {"task_id": task, "agent": "risk",
                            "responses": [{"challenge_id": "c1", "answer": "No recent complaints", "evidence": []}],
                            "vote": {"choice": "KEEP", "property_id": pid, "reason": "lowest risk"}}),
        "debate.verdict": ("ai_task", task, "service:ai-chair", verdict),
        "debate.explanation": ("ai_task", task, "service:ai-explainer",
                               {"task_id": task, "explanation_text": "We picked this home because...",
                                "measured_evidence": ["price 189 <= 250"], "generated_text_flag": True}),
        "ai.results": ("ai_task", task, "service:ai-chair",
                       {**verdict, "confidence": 0.82, "reasons": ["fits budget"], "risks": ["street parking only"],
                        "explanation_text": "We picked this home because...", "status": "AWAITING_APPROVAL"}),
        "ai.approvals": ("ai_task", task, G, {"task_id": task, "decision": "APPROVED", "by_actor": G}),
        "ui.metrics": ("metric", "notification_latency_ms", G,
                       {"metric": "notification_latency_ms", "value": 142, "context": {"channel": f"user:{G}"}}),
        "dlq.events": ("dlq", "booking.requested:0:42", "service:booking-worker",
                       {"original_topic": "booking.requested", "consumer_group": "booking-worker",
                        "reason": "INVALID_ENVELOPE", "error": "trace_id must be a UUID", "raw": "{}"}),
    }
    OUT.mkdir(exist_ok=True)
    for topic, (etype, eid, actor, payload) in samples.items():
        doc = {"entity_type": etype, "entity_id": eid, "actor_id": actor, "payload": payload}
        (OUT / f"{topic}.json").write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {len(samples)} samples to {OUT}")


if __name__ == "__main__":
    main()
