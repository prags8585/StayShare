"""Semantic cache similarity + entity guard, and model routing (presentation slides 5-6)."""

from app.agents.parser import regex_parse
from app.llm import router
from app.llm.semantic_cache import THRESHOLD, cosine, embed, entities

A = "I need a two-night stay in San Jose for two people, under $250 per night, with parking and a kitchen"
PARAPHRASE = "2 night stay San Jose for 2 guests below 250 dollars a night, need a kitchen and parking"
OTHER_BUDGET = "I need a two-night stay in San Jose for two people, under $300 per night, with parking and a kitchen"
OTHER_CITY = "I need a two-night stay in Oakland for two people, under $250 per night, with parking and a kitchen"


def test_paraphrase_is_similar_and_has_the_same_entities():
    assert cosine(embed(A), embed(PARAPHRASE)) >= THRESHOLD
    assert entities(A) == entities(PARAPHRASE)
    assert entities(A)["city"] == "san jose" and entities(A)["numbers"] == ["2", "250"]
    assert entities(A)["amenities"] == ["kitchen", "parking"]


def test_guard_blocks_other_budget_and_city_even_when_text_is_close():
    assert cosine(embed(A), embed(OTHER_BUDGET)) >= THRESHOLD  # lexically almost identical ...
    assert entities(A) != entities(OTHER_BUDGET)  # ... but the guard sees a different number
    assert entities(A) != entities(OTHER_CITY)
    assert entities(A) != entities(A.replace("parking and a kitchen", "a pool"))  # other amenities: no reuse


def test_unrelated_requests_are_far_apart():
    assert cosine(embed(A), embed("Family trip to San Diego for 4 people with a pool")) < THRESHOLD


def test_routing():
    tier, _ = router.route_parse(A, regex_parse(A))
    assert tier == "small"
    hard = "Maybe San Jose or Santa Cruz, flexible dates, somewhere quiet"
    assert router.route_parse(hard, regex_parse(hard))[0] == "frontier"
    assert router.route_explanation({"outcome": "CONSENSUS", "dissent": []})[0] == "small"
    assert router.route_explanation({"outcome": "RESOLVED_BY_RULE", "dissent": [{"agent": "risk"}]})[0] == "frontier"
    assert router.COST["frontier"] == 10 * router.COST["small"]
