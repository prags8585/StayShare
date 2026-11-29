"""Travel Coach (PDF 7.1): suggestions with measured match counts when nothing matches everything."""

from app.agents import coach
from tests.conftest import mk


async def test_coach_suggests_budget_amenity_and_city(pool, req):
    strict = {**req, "max_nightly_price": 60, "required_amenities": ["parking", "kitchen", "hot_tub"]}
    all3 = {"parking", "kitchen", "hot_tub"}
    pool += [mk(50, title="Oakland Match", city="Oakland", nightly_price=55.0, amenities=all3),
             mk(51, title="Hot Tub But Pricier", nightly_price=90.0, amenities=all3),
             mk(52, title="Cheap No Hot Tub", nightly_price=50.0, amenities={"parking", "kitchen"})]
    assert coach.full_matches(pool, strict) == []

    async def load(ci, co):
        return pool

    tips = await coach.suggest(strict, load)
    kinds = {t["kind"] for t in tips}
    assert {"city", "budget", "amenity"} <= kinds
    assert all(t["matches"] > 0 for t in tips)
    assert any(t["kind"] == "city" and t["change"]["city"] == "Oakland" for t in tips)
    budget = next(t for t in tips if t["kind"] == "budget")
    assert budget["change"]["max_nightly_price"] == 91 and budget["matches"] == 1
    assert next(t for t in tips if t["kind"] == "amenity")["change"] == {"drop_amenity": "hot_tub"}


async def test_coach_is_quiet_when_something_matches(pool, req):
    async def load(ci, co):
        return pool

    assert coach.full_matches(pool, req)  # the default request has full matches: the chair does not call the coach
