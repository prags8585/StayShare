"""Unit-test fixtures for the AI layer: a small synthetic pool with the same trap kinds as seed-v1."""

from datetime import datetime

import pytest

from app.scoring.core import Prop, Review

REQ = {"city": "San Jose", "guests": 2, "max_nightly_price": 250, "required_amenities": ["parking", "kitchen"],
       "min_rating": 4.5, "property_types": [], "check_in": "2027-01-10", "check_out": "2027-01-12", "nights": 2}


def pid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


def mk(n: int, **kw) -> Prop:
    base = dict(property_id=pid(n), host_id=f"host-{n}", title=f"Home {n}", city="San Jose", neighborhood="Downtown",
                property_type="APARTMENT", capacity=4, nightly_price=150.0, cleaning_fee=50.0, rating=4.6,
                review_count=8, amenities={"parking", "kitchen", "wifi"}, lat=37.33, lon=-121.88,
                host_response_rate=95.0, host_cancellations=0, host_reservations=10,
                reviews=[Review(5, "Clean, bright and close to everything.", datetime(2026, 9, 1))] * 3)
    base.update(kw)
    return Prop(**base)


DIRTY = [Review(2, "The apartment was dirty when we arrived and the bathroom was not cleaned.", datetime(2026, 9, 1)),
         Review(1, "Cleanliness was a real problem: stains on sheets and trash left behind.", datetime(2026, 8, 1)),
         Review(5, "Great location.", datetime(2026, 7, 1))]


@pytest.fixture
def pool() -> list[Prop]:
    return [
        # like the seed's cleanliness traps: cheap, well rated overall, but recent complaints
        mk(1, title="Cheap Close Trap", nightly_price=95.0, rating=4.7, review_count=9,
           reviews=DIRTY + [Review(5, "Great location, easy check-in.", datetime(2026, 6, 1))] * 6),
        mk(2, title="Solid Safe Home", nightly_price=180.0, rating=4.8, review_count=12),
        mk(3, title="Hidden Gem", nightly_price=140.0, rating=4.9, review_count=2,
           reviews=[Review(5, "Lovely and spotless.", datetime(2026, 9, 1))] * 2),
        mk(4, title="Popular Pricey", nightly_price=245.0, rating=4.6, review_count=40,
           amenities={"parking", "kitchen", "wifi", "pool", "gym"}),
        mk(5, title="Over Budget", nightly_price=320.0, rating=4.9, review_count=20),
        mk(6, title="Wrong City", city="Oakland"),
        mk(7, title="Too Small", capacity=1),
        mk(8, title="Booked", available=False),
        mk(9, title="No Kitchen", amenities={"parking", "wifi"}, nightly_price=120.0),
        mk(10, title="Flaky Host", nightly_price=130.0, host_cancellations=5, host_reservations=10,
           host_response_rate=40.0),
    ]


@pytest.fixture
def req() -> dict:
    return dict(REQ)
