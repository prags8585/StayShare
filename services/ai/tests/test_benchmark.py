"""Benchmark metrics and the offline runner (PDF 7.3.1). Synthetic labels: this tests the pipeline, not quality."""

from app.scoring.benchmark import CONFIGURATIONS, precision_at_10, rank_of, recall_at_10, run_config, score_request
from app.scoring.versions import default_config
from tests.conftest import pid

CFGS = {"matcher": ("matcher-v1", default_config("matcher-v1")), "risk": ("risk-rules-v1", default_config(
    "risk-rules-v1")), "fairness": ("fairness-v1", default_config("fairness-v1"))}


def test_metrics():
    pred = [f"p{i}" for i in range(12)]
    labels = ["p0", "p3", "p11", "x", "y"]
    assert precision_at_10(pred, labels) == 0.2  # p0, p3 in the top 10
    assert recall_at_10(pred, labels) == 0.4
    assert rank_of(pred, "p3") == 4 and rank_of(pred, "p11") == 11
    assert score_request(pred, labels)["rank_of_top_pick"] == 1


def test_every_configuration_runs_and_is_deterministic(pool, req):
    for config in CONFIGURATIONS:
        a, b = run_config(config, pool, req, CFGS), run_config(config, pool, req, CFGS)
        assert a == b and len(a["top10"]) >= 3, config
    full = run_config("debate_full", pool, req, CFGS)
    assert pid(1) != full["top10"][0]  # the cheap dirty trap never wins the full debate
