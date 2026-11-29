"""Explanation: measured evidence vs generated text, and the hallucination guard (PDF 13.6)."""

from app.agents.explainer import contradictions, deciding_factor, template

# the exact case seen live: Rose Garden won on risk, but the LLM claimed a better match and higher rating
EV = [{"role": "recommended", "property_id": "a", "title": "Rose Garden", "nightly_price": 150.18, "rating": 4.5,
       "review_count": 2, "match_score": 0.92, "risk": 0.0, "risk_severity": "LOW", "votes": 1},
      {"role": "rejected_alternative", "property_id": "b", "title": "Japantown", "nightly_price": 116.03,
       "rating": 5.0, "review_count": 3, "match_score": 0.97, "risk": 0.09, "risk_severity": "LOW", "votes": 1}]
V = {"outcome": "RESOLVED_BY_RULE", "decision_rule": "rule", "risks": [], "dissent": [{"agent": "fairness"}],
     "missing_agents": [], "rejected_alternative": {"property_id": "b", "why_lower": "lower combined score"}}

WRONG = ("We chose the Rose Garden apartment because it has a better match score and slightly higher guest rating "
         "than the Japantown option.")


def test_guard_catches_the_live_hallucination():
    wrong = contradictions(WRONG, EV)
    assert len(wrong) == 2 and any("rating" in w for w in wrong) and any("match_score" in w for w in wrong)


def test_guard_accepts_true_claims_about_either_home():
    ok = "Rose Garden has lower risk. Japantown is cheaper and has a better match but more risk."
    assert contradictions(ok, EV) == []  # these claims are about the alternative, and they are true
    assert contradictions("Rose Garden is cheaper.", EV)  # this one is false
    assert contradictions("The Japantown option has a perfect rating.", EV) == []


def test_deciding_factor_is_measured():
    s = deciding_factor(V, EV)
    assert "better on risk 0.00 vs 0.09" in s and "worse on match score 0.92 vs 0.97" in s
    assert "nightly price 150.18 vs 116.03" in s


def test_template_uses_the_measured_factor():
    t = template(V, EV)
    assert "Rose Garden" in t and "risk 0.00 vs 0.09" in t and "Disagreed: fairness" in t
