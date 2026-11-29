"""Action allow-list (PDF 7.5.1 "Safety and permissions", main.md: harness/safety.py).

Agents may only read data and publish to their own debate topics. They may NOT confirm a booking, change availability,
send a message or take any other external action. Those need a human: the guest approves the recommendation in the UI
and then books it themselves through the normal booking flow. The AI never books.

Enforced in two places:
  * `publish_allowed()` is checked by every agent before it publishes (agents.base.publish);
  * agents have no HTTP client at all, and `check_http()` rejects any write path if one is ever added.
"""

from __future__ import annotations

from stayshare_common.topics import Topics

AGENT_TOPICS: dict[str, set[str]] = {
    "parser": {Topics.AI_PARSED},
    "matcher": {Topics.DEBATE_ROUND_0, Topics.DEBATE_ROUND_2},
    "risk": {Topics.DEBATE_ROUND_0, Topics.DEBATE_ROUND_2},
    "fairness": {Topics.DEBATE_ROUND_0, Topics.DEBATE_ROUND_2},
    "explainer": {Topics.DEBATE_EXPLANATION},
    "chair": {Topics.DEBATE_ROUND_1, Topics.DEBATE_VERDICT, Topics.AI_RESULTS},
}

# External actions that always need a human decision first.
PROHIBITED_WITHOUT_APPROVAL = {
    "POST /bookings/request": "confirm or request a booking",
    "POST /bookings/approve": "approve a booking",
    "POST /bookings/cancel": "cancel a booking",
    "POST /properties/availability": "change availability",
    "POST /properties/update": "change a listing",
    "POST /messages/send": "send a message",
    "POST /threads/open": "open a conversation",
    "POST /reviews/create": "write a review",
}


class SafetyViolation(Exception):
    pass


def publish_allowed(agent: str, topic: str) -> None:
    if topic not in AGENT_TOPICS.get(agent, set()):
        raise SafetyViolation(f"agent {agent!r} may not publish to {topic!r}")


def check_http(agent: str, method: str, path: str) -> None:
    """Agents may never call another service's write endpoint (and in practice have no HTTP client)."""
    key = f"{method.upper()} {path}"
    if key in PROHIBITED_WITHOUT_APPROVAL:
        raise SafetyViolation(f"agent {agent!r} may not {PROHIBITED_WITHOUT_APPROVAL[key]} ({key}) "
                              "without human approval")
    if method.upper() != "GET":
        raise SafetyViolation(f"agent {agent!r} may not call {key}: agents are read-only")
