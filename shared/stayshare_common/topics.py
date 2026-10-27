"""Kafka topic names, message-key rules and required payload fields (main.md Section 6.3).

Keep in sync with infra/kafka/create_topics.sh (shared/tests/test_topics.py checks it).
"""

from __future__ import annotations

from typing import Any


class Topics:
    USER_CREATED = "user.created"
    USER_UPDATED = "user.updated"
    PROPERTY_CREATED = "property.created"
    PROPERTY_UPDATED = "property.updated"
    PROPERTY_DELETED = "property.deleted"
    PROPERTY_SAVED = "property.saved"
    PROPERTY_VIEWED = "property.viewed"
    AVAILABILITY_UPDATED = "availability.updated"
    BOOKING_REQUESTED = "booking.requested"
    BOOKING_PENDING = "booking.pending"
    BOOKING_REJECTED = "booking.rejected"
    BOOKING_APPROVED = "booking.approved"
    BOOKING_DECLINED = "booking.declined"
    BOOKING_CANCELLED = "booking.cancelled"
    BOOKING_EXPIRED = "booking.expired"
    MESSAGE_SENT = "message.sent"
    REVIEW_CREATED = "review.created"
    REVIEW_RESPONDED = "review.responded"
    AI_REQUESTS = "ai.requests"
    AI_PARSED = "ai.parsed"
    DEBATE_ROUND_0 = "debate.round.0"
    DEBATE_ROUND_1 = "debate.round.1"
    DEBATE_ROUND_2 = "debate.round.2"
    DEBATE_VERDICT = "debate.verdict"
    DEBATE_EXPLANATION = "debate.explanation"
    AI_RESULTS = "ai.results"
    AI_APPROVALS = "ai.approvals"
    UI_METRICS = "ui.metrics"
    DLQ_EVENTS = "dlq.events"

    ALL: tuple[str, ...] = ()


Topics.ALL = tuple(v for k, v in vars(Topics).items() if k.isupper() and isinstance(v, str))

# Required payload fields per topic. Optional fields ("?" in main.md) are not listed.
REQUIRED_PAYLOAD_FIELDS: dict[str, tuple[str, ...]] = {
    Topics.USER_CREATED: ("user_id", "role", "changed_fields"),
    Topics.USER_UPDATED: ("user_id", "role", "changed_fields"),
    Topics.PROPERTY_CREATED: ("property_id", "host_id", "changed_fields", "nightly_price", "status", "version"),
    Topics.PROPERTY_UPDATED: ("property_id", "host_id", "changed_fields", "nightly_price", "status", "version"),
    Topics.PROPERTY_DELETED: ("property_id", "host_id"),
    Topics.PROPERTY_SAVED: ("property_id", "guest_id", "saved"),
    Topics.PROPERTY_VIEWED: ("property_id", "source"),
    Topics.AVAILABILITY_UPDATED: ("property_id", "availability_id", "start_date", "end_date", "status", "version"),
    Topics.BOOKING_REQUESTED: ("reservation_id", "property_id", "guest_id", "check_in", "check_out", "guest_count"),
    Topics.BOOKING_PENDING: ("reservation_id", "property_id", "guest_id", "host_id", "check_in", "check_out",
                             "guest_count", "total_price", "hold_expires_at"),
    Topics.BOOKING_REJECTED: ("reservation_id", "property_id", "guest_id", "check_in", "check_out",
                              "reason_code", "message"),
    Topics.MESSAGE_SENT: ("message_id", "thread_id", "sender_id", "receiver_id", "preview", "sent_at"),
    Topics.REVIEW_CREATED: ("review_id", "reservation_id", "property_id", "guest_id", "host_id", "rating"),
    Topics.REVIEW_RESPONDED: ("review_id", "property_id", "host_id"),
    Topics.AI_REQUESTS: ("task_id", "guest_id", "request_text", "property_pool", "agent_versions"),
    Topics.AI_PARSED: ("task_id", "requirements", "parser_method", "confidence"),
    Topics.DEBATE_ROUND_0: ("task_id", "agent", "agent_version", "ranking", "confidence", "reflection"),
    Topics.DEBATE_ROUND_1: ("task_id", "disagreement", "challenges"),
    Topics.DEBATE_ROUND_2: ("task_id", "agent", "responses", "vote"),
    Topics.DEBATE_VERDICT: ("task_id", "outcome", "recommended_property_id", "top10", "vote_tally",
                            "decision_rule", "dissent", "missing_agents", "rejected_alternative"),
    Topics.DEBATE_EXPLANATION: ("task_id", "explanation_text", "measured_evidence", "generated_text_flag"),
    Topics.AI_RESULTS: ("task_id", "outcome", "recommended_property_id", "top10", "vote_tally", "decision_rule",
                        "dissent", "missing_agents", "rejected_alternative", "confidence", "reasons", "risks",
                        "explanation_text", "status"),
    Topics.AI_APPROVALS: ("task_id", "decision", "by_actor"),
    Topics.UI_METRICS: ("metric", "value", "context"),
    Topics.DLQ_EVENTS: ("original_topic", "consumer_group", "reason", "error", "raw"),
}
_BOOKING_TRANSITION = ("reservation_id", "property_id", "guest_id", "host_id", "check_in", "check_out",
                       "from_status", "to_status")
for _t in (Topics.BOOKING_APPROVED, Topics.BOOKING_DECLINED, Topics.BOOKING_CANCELLED, Topics.BOOKING_EXPIRED):
    REQUIRED_PAYLOAD_FIELDS[_t] = _BOOKING_TRANSITION


def missing_payload_fields(topic: str, payload: dict[str, Any]) -> list[str]:
    return [f for f in REQUIRED_PAYLOAD_FIELDS.get(topic, ()) if f not in payload]


def default_key(event_type: str, payload: dict[str, Any], trace_id: str) -> str:
    """Message-key rule from main.md 6.3: keeps one property's / thread's / debate's events in order."""
    prefix = event_type.split(".", 1)[0]
    if prefix in ("booking", "property", "availability", "review"):
        return str(payload["property_id"])
    if event_type == Topics.MESSAGE_SENT:
        return str(payload["thread_id"])
    if prefix == "user":
        return str(payload["user_id"])
    return trace_id  # ai.*, debate.*, ui.metrics, dlq.events
