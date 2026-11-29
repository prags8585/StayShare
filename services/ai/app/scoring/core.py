"""Deterministic scoring for every analysis agent and the no-model baseline (main.md Phase 5, "Agents").

Pure functions over a property pool (loaded read-only by app.dal) and the parsed requirements. No I/O, no LLM,
no randomness: the same pool + requirements + config always give the same ranking, which is what makes the
benchmark repeatable and the debate rebuildable from stored messages.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

# --------------------------------------------------------------------------------------------- data shapes


@dataclass
class Review:
    rating: int
    text: str
    created: datetime | None = None


@dataclass
class Prop:
    property_id: str
    host_id: str
    title: str
    city: str
    neighborhood: str | None
    property_type: str
    capacity: int
    nightly_price: float
    cleaning_fee: float
    rating: float | None
    review_count: int
    amenities: set[str]
    lat: float | None = None
    lon: float | None = None
    status: str = "ACTIVE"
    available: bool = True                 # free for the requested dates (no PENDING/CONFIRMED/BLOCKED overlap)
    host_response_rate: float | None = None
    host_cancellations: int = 0            # host-cancelled reservations across the host's listings
    host_reservations: int = 0
    reviews: list[Review] = field(default_factory=list)


# words that mark a review as a complaint (used for display in the labeling tool; the risk agent has its own config)
COMPLAINT_HINTS = ("dirty", "not cleaned", "stains", "trash", "broken", "missing", "did not respond", "cancelled",
                   "no parking", "noisy", "slow")


def requirement(req: dict[str, Any], key: str, default: Any = None) -> Any:
    v = req.get(key)
    return default if v in (None, "", []) else v


# --------------------------------------------------------------------------------------------- hard filters


def hard_filter_failures(p: Prop, req: dict[str, Any]) -> list[str]:
    """Constraints no ranking may break: ACTIVE, city, capacity, dates free (main.md: matcher hard filters)."""
    out = []
    if p.status != "ACTIVE":
        out.append("not active")
    city = requirement(req, "city")
    if city and p.city.lower() != str(city).lower():
        out.append(f"not in {city}")
    guests = requirement(req, "guests", 1)
    if p.capacity < int(guests):
        out.append(f"sleeps {p.capacity} < {guests} guests")
    if not p.available:
        out.append("dates not available")
    return out


def candidates(pool: list[Prop], req: dict[str, Any]) -> list[Prop]:
    return [p for p in pool if not hard_filter_failures(p, req)]


def soft_constraint_misses(p: Prop, req: dict[str, Any]) -> list[str]:
    """Guest preferences a listing misses: budget, amenities, rating, property type."""
    out = []
    mx = requirement(req, "max_nightly_price")
    if mx and p.nightly_price > float(mx):
        out.append(f"${p.nightly_price:.0f}/night is over the ${float(mx):.0f} budget")
    missing = sorted(set(requirement(req, "required_amenities", [])) - p.amenities)
    if missing:
        out.append("missing " + ", ".join(missing))
    mr = requirement(req, "min_rating")
    if mr and (p.rating is None or p.rating < float(mr)):
        out.append(f"rating {p.rating if p.rating is not None else 'none'} below {mr}")
    types = [t.upper() for t in requirement(req, "property_types", [])]
    if types and p.property_type.upper() not in types:
        out.append(f"type {p.property_type.lower()} not requested")
    return out


def evidence_for(p: Prop) -> list[dict[str, str]]:
    return [{"source": "properties", "ref": p.property_id}]


def _item(p: Prop, score: float, reasons: list[str], evidence: list[dict[str, str]], **extra: Any) -> dict[str, Any]:
    return {"property_id": p.property_id, "score": round(max(0.0, min(1.0, score)), 4), "reasons": reasons,
            "evidence": evidence, "nightly_price": round(p.nightly_price, 2), **extra}


def _top(items: list[dict[str, Any]], n: int = 10) -> list[dict[str, Any]]:
    # ties: lower price first, then id, so the order never depends on dict/set iteration
    return sorted(items, key=lambda i: (-i["score"], i["nightly_price"], i["property_id"]))[:n]


# --------------------------------------------------------------------------------------------- matcher


def _price_fit(p: Prop, req: dict[str, Any], tolerance: float, prices: list[float], cfg_slope: float = 0.0) -> float:
    mx = requirement(req, "max_nightly_price")
    if mx:
        mx = float(mx)
        if p.nightly_price <= mx:
            # v1: every home inside the budget fits equally (1.0). `value_slope` (proposed from guest feedback)
            # makes cheaper homes inside the budget fit slightly better.
            return 1.0 - cfg_slope * (p.nightly_price / mx)
        return max(0.0, 1.0 - (p.nightly_price - mx) / (mx * tolerance))
    if not prices:
        return 1.0
    lo, hi = min(prices), max(prices)
    return 1.0 if hi == lo else 1.0 - (p.nightly_price - lo) / (hi - lo)


def _amenity_fit(p: Prop, req: dict[str, Any]) -> float:
    want = set(requirement(req, "required_amenities", []))
    return 1.0 if not want else len(want & p.amenities) / len(want)


def _rating_fit(p: Prop, unknown: float) -> float:
    return unknown if p.rating is None else max(0.0, min(1.0, (float(p.rating) - 3.0) / 2.0))


def _location_fit(p: Prop, req: dict[str, Any], centre: tuple[float, float] | None) -> float:
    hood = requirement(req, "neighborhood")
    if hood and p.neighborhood:
        return 1.0 if p.neighborhood.lower() == str(hood).lower() else 0.4
    if centre and p.lat is not None and p.lon is not None:
        km = math.dist((p.lat, p.lon), centre) * 111.0
        return max(0.0, 1.0 - km / 15.0)
    return 0.5


def match_scores(pool: list[Prop], req: dict[str, Any], cfg: dict[str, Any]) -> dict[str, tuple[float, dict]]:
    """property_id -> (match score, components) for every candidate passing the hard filters."""
    cands = candidates(pool, req)
    w = cfg["weights"]
    prices = [p.nightly_price for p in cands]
    pts = [(p.lat, p.lon) for p in cands if p.lat is not None and p.lon is not None]
    centre = (statistics.fmean(a for a, _ in pts), statistics.fmean(b for _, b in pts)) if pts else None
    out = {}
    for p in cands:
        price = _price_fit(p, req, cfg["price_tolerance"], prices, cfg.get("value_slope", 0.0))
        comp = {"amenities": _amenity_fit(p, req), "price": price,
                "rating": _rating_fit(p, cfg["unknown_rating"]), "location": _location_fit(p, req, centre)}
        out[p.property_id] = (sum(w[k] * comp[k] for k in w) / sum(w.values()), comp)
    return out


def rank_matcher(pool: list[Prop], req: dict[str, Any], cfg: dict[str, Any], n: int = 10) -> list[dict[str, Any]]:
    by_id = {p.property_id: p for p in pool}
    items = []
    for pid, (score, comp) in match_scores(pool, req, cfg).items():
        p = by_id[pid]
        reasons = [f"amenities {comp['amenities']:.0%}", f"price fit {comp['price']:.2f}",
                   f"rating {p.rating if p.rating is not None else 'new'}"]
        reasons += soft_constraint_misses(p, req)
        items.append(_item(p, score, reasons, evidence_for(p), components={k: round(v, 3) for k, v in comp.items()}))
    return _top(items, n)


# --------------------------------------------------------------------------------------------- risk


def _median_prices(pool: list[Prop]) -> dict[tuple[str, str], float]:
    groups: dict[tuple[str, str], list[float]] = {}
    for p in pool:
        groups.setdefault((p.city, p.property_type), []).append(p.nightly_price)
    return {k: statistics.median(v) for k, v in groups.items()}


def risk_profile(p: Prop, cfg: dict[str, Any], medians: dict[tuple[str, str], float],
                 now: datetime | None = None) -> dict[str, Any]:
    """Risk in [0, 1] with severity and the evidence behind every flag."""
    w = cfg["weights"]
    flags: list[str] = []
    evidence: list[dict[str, str]] = []
    cutoff = (now or datetime.now()).replace(tzinfo=None) - timedelta(days=cfg["recent_days"])
    complaints = 0
    for r in p.reviews:
        if r.created is not None and r.created.replace(tzinfo=None) < cutoff:
            continue
        text = r.text.lower()
        kinds = [k for k, words in cfg["complaint_keywords"].items() if any(word in text for word in words)]
        if kinds:
            complaints += 1
            flags.append(f"review complaint ({', '.join(kinds)}): \"{r.text[:70]}\"")
            evidence.append({"source": "reviews", "ref": p.property_id})
    # complaint share; `complaint_prior` (risk-rules-v2) adds that many virtual clean reviews so one complaint on a
    # brand-new listing does not weigh like a pattern (fairness test "review_count", PDF 13.7)
    prior = cfg.get("complaint_prior", 0)
    n_reviews = max(1, len(p.reviews) + prior)
    complaint_part = min(1.0, complaints / n_reviews * 2) if complaints else 0.0

    cancel_rate = p.host_cancellations / p.host_reservations if p.host_reservations else 0.0
    cancel_part = min(1.0, cancel_rate * 5)
    if p.host_cancellations >= 2:
        flags.append(f"host cancelled {p.host_cancellations} of {p.host_reservations} stays")
        evidence.append({"source": "reservations", "ref": p.host_id})

    median = medians.get((p.city, p.property_type))
    outlier_part = 0.0
    if median:
        ratio = p.nightly_price / median
        if ratio < cfg["outlier_low"] or ratio > cfg["outlier_high"]:
            outlier_part = 1.0
            flags.append(f"price ${p.nightly_price:.0f} is {ratio:.1f}x the ${median:.0f} median for "
                         f"{p.property_type.lower()} in {p.city}")
            evidence.append({"source": "properties", "ref": p.property_id})

    resp_part = 0.0
    if p.host_response_rate is not None and p.host_response_rate < 70:
        resp_part = 1.0 - p.host_response_rate / 100
        flags.append(f"host answers {p.host_response_rate:.0f}% of messages")
        evidence.append({"source": "hosts", "ref": p.host_id})

    risk = (w["complaints"] * complaint_part + w["host_cancellations"] * cancel_part
            + w["price_outlier"] * outlier_part + w["host_response"] * resp_part) / sum(w.values())
    if risk >= cfg["high_risk"] or complaints >= cfg["high_complaints"]:
        severity = "HIGH"
    elif risk >= cfg["medium_risk"] or complaints:
        severity = "MEDIUM"
    else:
        severity = "LOW"
    return {"risk": round(risk, 4), "severity": severity, "complaints": complaints, "flags": flags,
            "evidence": evidence or [{"source": "properties", "ref": p.property_id}]}


def rank_risk(pool: list[Prop], req: dict[str, Any], cfg: dict[str, Any], match_cfg: dict[str, Any],
              n: int = 10, now: datetime | None = None) -> list[dict[str, Any]]:
    """Ranks by match x (1 - risk) and lists the evidence for every risk flag (main.md: risk agent)."""
    by_id = {p.property_id: p for p in pool}
    medians = _median_prices(pool)
    items = []
    for pid, (match, _) in match_scores(pool, req, match_cfg).items():
        p = by_id[pid]
        prof = risk_profile(p, cfg, medians, now)
        reasons = [f"risk {prof['risk']:.2f} ({prof['severity']})"] + (prof["flags"] or ["no risk signals found"])
        items.append(_item(p, match * (1 - prof["risk"]), reasons, evidence_for(p) + prof["evidence"],
                           risk=prof["risk"], severity=prof["severity"], match=round(match, 4)))
    return _top(items, n)


# --------------------------------------------------------------------------------------------- fairness


def is_hidden_gem(p: Prop, req: dict[str, Any], cfg: dict[str, Any]) -> bool:
    return (not soft_constraint_misses(p, req) and p.rating is not None
            and p.rating >= cfg["hidden_gem_min_rating"] and p.review_count <= cfg["hidden_gem_max_reviews"])


def rank_fairness(pool: list[Prop], req: dict[str, Any], cfg: dict[str, Any], n: int = 10) -> list[dict[str, Any]]:
    """The skeptic's own top 10: constraint satisfaction first, rating without a popularity bonus, value for money.

    It deliberately ignores review_count and host tenure (signals that favour already-popular listings) and lifts
    "good but ignored" listings: they meet every constraint and are highly rated but have few reviews.
    """
    cands = candidates(pool, req)
    w = cfg["weights"]
    prices = [p.nightly_price for p in cands] or [1.0]
    lo, hi = min(prices), max(prices)
    items = []
    soft_total = 4
    for p in cands:
        misses = soft_constraint_misses(p, req)
        constraints = 1 - len(misses) / soft_total
        rating = 0.6 if p.rating is None else max(0.0, min(1.0, (float(p.rating) - 3.0) / 2.0))
        value = 1.0 if hi == lo else 1 - (p.nightly_price - lo) / (hi - lo)
        score = (w["constraints"] * constraints + w["rating"] * rating + w["value"] * value) / sum(w.values())
        reasons = [f"meets {soft_total - len(misses)}/{soft_total} preferences"] + misses
        gem = is_hidden_gem(p, req, cfg)
        if gem:
            score += cfg["hidden_gem_boost"]
            reasons.append(f"good but ignored: rated {p.rating} from only {p.review_count} review(s)")
        items.append(_item(p, score, reasons, evidence_for(p), hidden_gem=gem, review_count=p.review_count))
    return _top(items, n)


def popularity_bias_flags(pool: list[Prop], picks: dict[str, str], req: dict[str, Any],
                          cfg: dict[str, Any]) -> list[str]:
    """Flags other agents' top picks that look chosen for popularity or price rather than fit."""
    by_id = {p.property_id: p for p in pool}
    gems = [p for p in candidates(pool, req) if is_hidden_gem(p, req, cfg)]
    out = []
    for agent, pid in picks.items():
        p = by_id.get(pid)
        if p is None:
            continue
        if p.review_count >= cfg["popularity_review_count"] and gems:
            out.append(f"{agent}'s pick has {p.review_count} reviews while {len(gems)} listing(s) meet every "
                       f"preference with a {cfg['hidden_gem_min_rating']}+ rating but few reviews")
        misses = soft_constraint_misses(p, req)
        if misses:
            out.append(f"{agent}'s pick misses the guest's preferences: {'; '.join(misses)}")
    return out


# --------------------------------------------------------------------------------------------- baseline


def rank_baseline(pool: list[Prop], req: dict[str, Any], n: int = 10) -> list[dict[str, Any]]:
    """PDF 7.3.1 trivial baseline: count of matching filters + required amenities, no model."""
    items = []
    want = set(requirement(req, "required_amenities", []))
    for p in pool:
        if p.status != "ACTIVE":
            continue
        filters = [
            not requirement(req, "city") or p.city.lower() == str(req["city"]).lower(),
            p.capacity >= int(requirement(req, "guests", 1)),
            p.available,
            not requirement(req, "max_nightly_price") or p.nightly_price <= float(req["max_nightly_price"]),
            not requirement(req, "min_rating") or (p.rating is not None and p.rating >= float(req["min_rating"])),
            not requirement(req, "property_types")
            or p.property_type.upper() in [t.upper() for t in req["property_types"]],
        ]
        count = sum(filters) + len(want & p.amenities)
        total = len(filters) + len(want)
        items.append(_item(p, count / total, [f"{count}/{total} filters matched"], evidence_for(p)))
    return _top(items, n)


# --------------------------------------------------------------------------------------------- debate maths


def jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    return 1.0 if not sa and not sb else len(sa & sb) / len(sa | sb)


def disagreement(rankings: dict[str, list[dict[str, Any]]], k: int = 5) -> dict[str, Any]:
    """1 - mean pairwise Jaccard of the top-k sets, plus each agent's top 1 (main.md debate rules)."""
    tops = {a: [i["property_id"] for i in r[:k]] for a, r in rankings.items()}
    agents = sorted(tops)
    pairs = [(x, y) for i, x in enumerate(agents) for y in agents[i + 1:]]
    value = 1 - statistics.fmean(jaccard(tops[x], tops[y]) for x, y in pairs) if pairs else 0.0
    top1 = {a: (r[0]["property_id"] if r else None) for a, r in rankings.items()}
    return {"metric": f"1 - mean pairwise jaccard(top{k})", "value": round(value, 4), "top1_by_agent": top1,
            "top1_differs": len({v for v in top1.values() if v}) > 1}
