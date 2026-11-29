"""Versioned agent configurations (main.md Phase 5, "Self-improvement").

A config is never edited in place: a change becomes a new version (matcher-v2) that is stored in Mongo
`agent_versions` as CANDIDATE, benchmarked, and only becomes ACTIVE when a human promotes it. These v1 defaults are
upserted at ai-service start-up so a fresh stack always has one ACTIVE version per agent.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

DEFAULT_VERSIONS: dict[str, dict[str, Any]] = {
    "matcher-v1": {
        "agent": "matcher",
        "config": {
            # score = sum(weight * component); every component is in [0, 1]
            "weights": {"amenities": 0.35, "price": 0.30, "rating": 0.25, "location": 0.10},
            "price_tolerance": 0.5,      # price fit falls linearly to 0 at max_price * (1 + tolerance)
            "unknown_rating": 0.5,       # neutral score for a listing without reviews
        },
    },
    "risk-rules-v1": {
        "agent": "risk",
        "config": {
            "weights": {"complaints": 0.40, "host_cancellations": 0.30, "price_outlier": 0.15,
                        "host_response": 0.15},
            "complaint_keywords": {
                "cleanliness": ["dirty", "not cleaned", "stains", "trash", "messy", "cleanliness"],
                "broken_or_missing": ["broken", "missing", "no parking spot", "was listed but"],
                "no_response": ["did not respond", "no response", "never replied"],
                "cancellation": ["cancelled our", "host cancelled", "cancelled last minute"],
            },
            "recent_days": 365,
            "high_risk": 0.45,           # risk >= this -> severity HIGH (dropped by the chair's decision rule)
            "medium_risk": 0.20,
            "high_complaints": 2,        # >= this many complaining reviews -> at least HIGH severity
            "outlier_low": 0.5,          # price < 0.5 x city/type median, or
            "outlier_high": 2.2,         # price > 2.2 x median -> outlier
        },
    },
    "risk-rules-v2": {
        "agent": "risk",
        "status": "CANDIDATE",  # proposed after the PDF 13.7 fairness test; a person must promote it
        "derived_from": "risk-rules-v1",
        "reason": "fairness test review_count: one mild complaint out of 2 reviews was scored as a pattern",
        "config": None,  # filled below: v1 + complaint_prior
    },
    "fairness-v1": {
        "agent": "fairness",
        "config": {
            "weights": {"constraints": 0.55, "rating": 0.30, "value": 0.15},
            "hidden_gem_min_rating": 4.5,
            "hidden_gem_max_reviews": 3,
            "hidden_gem_boost": 0.08,
            "popularity_review_count": 15,   # "popular" listing threshold for the bias check
        },
    },
    "chair-v1": {
        "agent": "chair",
        "config": {
            "challenge_disagreement": 0.4,  # 1 - mean pairwise Jaccard(top-5) >= this -> challenge
            "rule_weights": {"match": 0.5, "safety": 0.5},
            "drop_severity": "HIGH",
        },
    },
}

DEFAULT_VERSIONS["risk-rules-v2"]["config"] = {**deepcopy(DEFAULT_VERSIONS["risk-rules-v1"]["config"]),
                                              "complaint_prior": 6}

ACTIVE_BY_AGENT = {"matcher": "matcher-v1", "risk": "risk-rules-v1", "fairness": "fairness-v1", "chair": "chair-v1"}


def default_config(version: str) -> dict[str, Any]:
    """The built-in config for a version, or the agent's v1 config for an unknown version name."""
    if version in DEFAULT_VERSIONS:
        return deepcopy(DEFAULT_VERSIONS[version]["config"])
    agent = version.split("-", 1)[0]
    return deepcopy(DEFAULT_VERSIONS[ACTIVE_BY_AGENT.get(agent, "matcher-v1")]["config"])
