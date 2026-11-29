"""Deterministic agent scoring (main.md Phase 5 "Agents")."""

from app.scoring import core
from app.scoring.versions import default_config
from tests.conftest import pid

M = default_config("matcher-v1")
R = default_config("risk-rules-v1")
F = default_config("fairness-v1")


def ids(r):
    return [i["property_id"] for i in r]


def test_hard_filters_drop_wrong_city_capacity_and_booked(pool, req):
    got = {p.property_id for p in core.candidates(pool, req)}
    assert pid(6) not in got and pid(7) not in got and pid(8) not in got
    assert pid(1) in got and pid(5) in got  # over budget is a soft preference, not a hard filter


def test_matcher_is_deterministic_and_prefers_fit(pool, req):
    a, b = core.rank_matcher(pool, req, M), core.rank_matcher(pool, req, M)
    assert a == b
    assert ids(a).index(pid(9)) > ids(a).index(pid(2))  # missing kitchen ranks below a full match
    assert ids(a).index(pid(5)) > ids(a).index(pid(2))  # over budget ranks below in-budget
    assert all(i["evidence"] and i["reasons"] for i in a)


def test_matcher_puts_cheap_dirty_trap_near_the_top(pool, req):
    # the matcher does not read complaints, which is exactly why the debate needs a risk agent
    assert pid(1) in ids(core.rank_matcher(pool, req, M))[:3]


def test_risk_flags_complaints_and_flaky_host_with_evidence(pool, req):
    r = {i["property_id"]: i for i in core.rank_risk(pool, req, R, M)}
    assert r[pid(1)]["severity"] == "HIGH"
    assert any("complaint" in x for x in r[pid(1)]["reasons"])
    assert any(e["source"] == "reviews" for e in r[pid(1)]["evidence"])
    assert r[pid(10)]["severity"] in ("MEDIUM", "HIGH")
    assert any("cancelled" in x for x in r[pid(10)]["reasons"])
    assert r[pid(2)]["severity"] == "LOW"
    assert ids(core.rank_risk(pool, req, R, M))[0] != pid(1)


def test_fairness_lifts_hidden_gem_and_ignores_popularity(pool, req):
    f = core.rank_fairness(pool, req, F)
    assert f[0]["property_id"] == pid(3)
    assert f[0]["hidden_gem"] is True
    flags = core.popularity_bias_flags(pool, {"matcher": pid(4)}, req, F)
    assert any("40 reviews" in x for x in flags)


def test_baseline_counts_filters_without_a_model(pool, req):
    b = core.rank_baseline(pool, req)
    top = b[0]
    assert top["score"] == 1.0 and "filters matched" in top["reasons"][0]
    assert pid(6) not in ids(b)[:5]


def test_disagreement_metric():
    r1 = [{"property_id": x} for x in "abcde"]
    r2 = [{"property_id": x} for x in "abcde"]
    r3 = [{"property_id": x} for x in "vwxyz"]
    assert core.disagreement({"m": r1, "r": r2})["value"] == 0.0
    d = core.disagreement({"m": r1, "r": r2, "f": r3})
    assert round(d["value"], 3) == round(1 - (1 + 0 + 0) / 3, 3)
    assert d["top1_differs"] is True


def test_risk_v2_stops_punishing_new_listings_for_one_review(pool, req):
    """PDF 13.7 fairness test review_count: v1 scored one mild complaint out of 2 reviews like a pattern."""
    from datetime import datetime

    from app.scoring.core import Review
    from tests.conftest import mk

    good = Review(5, "Clean and bright.", datetime(2026, 9, 1))
    noisy = Review(3, "A bit noisy. Host did not respond for hours once.", datetime(2026, 9, 10))
    new, old = mk(60, reviews=[good, noisy], review_count=2), mk(61, reviews=[good] * 29 + [noisy], review_count=30)
    med = {("San Jose", "APARTMENT"): 150.0}

    def gap(cfg):
        return core.risk_profile(new, cfg, med)["risk"] - core.risk_profile(old, cfg, med)["risk"]

    v1, v2 = gap(R), gap(default_config("risk-rules-v2"))
    assert v1 > 0.15 and v2 < v1 / 3


def test_value_slope_prefers_cheaper_homes_inside_the_budget(pool, req):
    """v1 scores every in-budget home 1.0 on price (eval/weight_change.py); value_slope is the feedback fix."""
    v1 = {i["property_id"]: i["components"]["price"] for i in core.rank_matcher(pool, req, M, n=20)}
    assert v1[pid(1)] == v1[pid(2)] == 1.0  # $95 and $180 fit equally under a $250 budget
    v2 = {i["property_id"]: i["components"]["price"]
          for i in core.rank_matcher(pool, req, {**M, "value_slope": 0.3}, n=20)}
    assert v2[pid(1)] > v2[pid(2)]
