"""Search filter correctness on the seed data + mysql/mongo parity (Phase 2 DoD).

The oracle is db/seed/data/properties.json computed in plain Python, independent from both SQL and Mongo.
"""

import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text

SEED = json.loads((Path(__file__).parents[3] / "db/seed/data/properties.json").read_text())
SEED = [p for p in SEED if p["status"] == "ACTIVE"]


async def search(client, token_h, **body):
    body.setdefault("page_size", 50)
    res = await client.post("/properties/search", json=body, headers=token_h)
    assert res.status_code == 200, res.text
    return res


async def all_ids(client, h, **body) -> list[str]:
    """Walk every page, returning ids in result order."""
    out, page = [], 1
    while True:
        r = (await search(client, h, page=page, **body)).json()
        out += [i["property_id"] for i in r["items"]]
        if len(out) >= r["total"] or not r["items"]:
            assert len(out) == r["total"]
            return out
        page += 1


@pytest.fixture
async def guest_h(actors):
    return (await actors.guest())["h"]


@pytest.fixture(autouse=True)
async def _need_seed(db):
    async with db() as s:
        n = (await s.execute(text("SELECT COUNT(*) FROM properties WHERE title NOT LIKE 'ZTEST %'"))).scalar_one()
    if n < 200:
        pytest.skip("seed data not loaded (run `make seed`)")


# (name, request body, python predicate over the seed row)
CASES = [
    ("city", {"city": "San Jose"}, lambda p: p["city"] == "San Jose"),
    ("city case-insensitive", {"city": "san jose"}, lambda p: p["city"] == "San Jose"),
    ("guests", {"guests": 6}, lambda p: p["capacity"] >= 6),
    ("price range", {"min_price": 100, "max_price": 250}, lambda p: 100 <= p["nightly_price"] <= 250),
    ("max price", {"max_price": 80}, lambda p: p["nightly_price"] <= 80),
    ("types", {"property_types": ["CABIN", "VILLA"]}, lambda p: p["property_type"] in ("CABIN", "VILLA")),
    ("amenities ALL", {"amenities": ["wifi", "pool"]}, lambda p: {"wifi", "pool"} <= set(p["amenities"])),
    ("amenities 3", {"amenities": ["kitchen", "wifi", "parking"]},
     lambda p: {"kitchen", "wifi", "parking"} <= set(p["amenities"])),
    ("min rating", {"min_rating": 4.5}, lambda p: p["rating"] is not None and p["rating"] >= 4.5),
    ("host", {"host_id": SEED[0]["host_id"]}, lambda p: p["host_id"] == SEED[0]["host_id"]),
    ("text", {"text": "cabin"},
     lambda p: "cabin" in p["title"].lower() or "cabin" in (p["neighborhood"] or "").lower()),
    ("combined", {"city": "Oakland", "guests": 2, "max_price": 300, "amenities": ["wifi"], "min_rating": 3},
     lambda p: p["city"] == "Oakland" and p["capacity"] >= 2 and p["nightly_price"] <= 300
     and "wifi" in p["amenities"] and (p["rating"] or 0) >= 3 and p["rating"] is not None),
]


@pytest.mark.parametrize("strategy", ["mysql", "mongo"])
@pytest.mark.parametrize("name,body,pred", CASES, ids=[c[0] for c in CASES])
async def test_filter_matches_oracle(client, guest_h, name, body, pred, strategy):
    expected = {p["property_id"] for p in SEED if pred(p)}
    assert expected, f"oracle for {name} is empty: pick a better case"
    got = await all_ids(client, guest_h, strategy=strategy, **body)
    assert set(got) == expected and len(got) == len(expected)


@pytest.mark.parametrize("sort,key,rev", [("price_asc", "nightly_price", False), ("price_desc", "nightly_price", True)])
async def test_price_sort_order(client, guest_h, sort, key, rev):
    r = (await search(client, guest_h, city="San Francisco", sort=sort)).json()
    prices = [i[key] for i in r["items"]]
    assert prices == sorted(prices, reverse=rev) and len(prices) > 5


async def test_rating_sort_puts_unrated_last(client, guest_h):
    r = (await search(client, guest_h, sort="rating")).json()
    ratings = [i["rating"] for i in r["items"]]
    rated = [x for x in ratings if x is not None]
    assert rated == sorted(rated, reverse=True)
    assert ratings[:len(rated)] == rated  # no None before a rated item


async def test_pagination(client, guest_h):
    first = (await search(client, guest_h, page=1, page_size=10, sort="price_asc")).json()
    second = (await search(client, guest_h, page=2, page_size=10, sort="price_asc")).json()
    assert first["total"] == second["total"] > 20 and len(first["items"]) == 10
    assert not {i["property_id"] for i in first["items"]} & {i["property_id"] for i in second["items"]}
    assert max(i["nightly_price"] for i in first["items"]) <= min(i["nightly_price"] for i in second["items"])
    res = await client.post("/properties/search", json={"page_size": 51}, headers=guest_h)
    assert res.status_code == 400


async def test_search_validation(client, guest_h):
    for body in ({"check_in": "2031-01-01"}, {"check_in": "2031-01-05", "check_out": "2031-01-01"},
                 {"min_price": 500, "max_price": 100}, {"amenities": ["jacuzzi"]}, {"strategy": "sphinx"},
                 {"sort": "magic"}, {"flexible_days": 1},
                 {"check_in": "2031-01-01", "check_out": "2031-01-02", "flexible_days": 4}):
        res = await client.post("/properties/search", json=body, headers=guest_h)
        assert res.status_code == 400 and res.json()["error"]["code"] == "VALIDATION_ERROR", body


# ---------------------------------------------------------------------------- availability for dates
async def _upcoming_reservation(db):
    async with db() as s:
        row = (await s.execute(text(
            "SELECT property_id, host_id, check_in, check_out, status FROM reservations "
            "WHERE status IN ('CONFIRMED','PENDING') AND check_in > CURDATE() ORDER BY check_in LIMIT 1"))).first()
    if row is None:
        pytest.skip("no upcoming reservation in the seed")
    return row


@pytest.mark.parametrize("strategy", ["mysql", "mongo"])
async def test_taken_dates_are_excluded(client, guest_h, db, strategy):
    pid, host_id, ci, co, _ = await _upcoming_reservation(db)
    kw = dict(host_id=host_id, strategy=strategy)
    base = set(await all_ids(client, guest_h, **kw))
    assert pid in base

    inside = set(await all_ids(client, guest_h, check_in=ci.isoformat(), check_out=co.isoformat(), **kw))
    assert pid not in inside and inside < base

    # a partial overlap on either side is still taken
    partial = set(await all_ids(client, guest_h, check_in=(ci - timedelta(days=1)).isoformat(),
                                check_out=(ci + timedelta(days=1)).isoformat(), **kw))
    assert pid not in partial


@pytest.mark.parametrize("strategy", ["mysql", "mongo"])
async def test_host_block_excludes_property(client, db, actors, guest_h, strategy):
    from tests.conftest import make_body
    host = await actors.host()
    p = (await client.post("/properties/create", json=make_body(), headers=host["h"])).json()
    await client_sync(client, p["property_id"])
    d1, d2 = date(2033, 5, 10), date(2033, 5, 14)
    res = await client.post("/properties/availability", json={
        "property_id": p["property_id"], "action": "block", "start_date": d1.isoformat(), "end_date": d2.isoformat()},
        headers=host["h"])
    assert res.status_code == 200
    kw = dict(host_id=host["id"], strategy=strategy)
    assert p["property_id"] not in await all_ids(client, guest_h, check_in="2033-05-12", check_out="2033-05-13", **kw)
    assert p["property_id"] in await all_ids(client, guest_h, check_in="2033-05-14", check_out="2033-05-16", **kw)
    assert p["property_id"] in await all_ids(client, guest_h, check_in="2033-05-08", check_out="2033-05-10", **kw)


@pytest.mark.parametrize("strategy", ["mysql", "mongo"])
async def test_flexible_dates_return_nearest_available_window(client, actors, guest_h, strategy):
    """Original feature: an exact conflict falls back to the nearest free date, once per property."""
    from tests.conftest import make_body

    host = await actors.host()
    body = make_body()
    body["title"] = "ZTEST Flexible date cabin"
    p = (await client.post("/properties/create", json=body, headers=host["h"])).json()
    await client_sync(client, p["property_id"])
    blocked = await client.post("/properties/availability", json={
        "property_id": p["property_id"], "action": "block",
        "start_date": "2034-06-10", "end_date": "2034-06-11"}, headers=host["h"])
    assert blocked.status_code == 200

    exact = (await search(client, guest_h, host_id=host["id"], strategy=strategy,
                          check_in="2034-06-10", check_out="2034-06-11")).json()
    assert exact["items"] == []

    flexible = (await search(client, guest_h, host_id=host["id"], strategy=strategy,
                             check_in="2034-06-10", check_out="2034-06-11", flexible_days=3)).json()
    assert flexible["total"] == 1 and len(flexible["items"]) == 1
    result = flexible["items"][0]
    assert result["property_id"] == p["property_id"]
    assert result["available_check_in"] == "2034-06-09"
    assert result["available_check_out"] == "2034-06-10"
    assert result["date_shift_days"] == -1


async def client_sync(client, pid):
    """The mongo strategy reads the denormalised copy, which the property-search-sync consumer maintains."""
    from app import dal
    await dal.sync_search_doc(pid)


# ---------------------------------------------------------------------------- mysql vs mongo parity
PARITY_QUERIES = [
    {}, {"city": "San Diego"}, {"city": "Santa Cruz", "sort": "price_desc"}, {"guests": 8, "sort": "rating"},
    {"min_price": 90, "max_price": 400, "sort": "price_asc"}, {"property_types": ["HOUSE", "CONDO"]},
    {"amenities": ["wifi", "kitchen", "heating"], "sort": "rating"}, {"min_rating": 4.0, "sort": "price_asc"},
    {"text": "cozy"}, {"text": "Downtown", "city": "San Jose"},
    {"city": "Los Angeles", "guests": 3, "max_price": 500, "amenities": ["wifi"], "sort": "price_desc"},
    {"host_id": SEED[3]["host_id"]}, {"city": "Oakland", "page": 2, "page_size": 5, "sort": "price_asc"},
    {"min_rating": 3.5, "property_types": ["VILLA"], "sort": "relevance"},
]


@pytest.mark.parametrize("q", PARITY_QUERIES, ids=lambda q: json.dumps(q, sort_keys=True)[:70])
async def test_mysql_and_mongo_return_identical_results(client, guest_h, q):
    """Same dataset, same query: identical ids, order, totals and fields."""
    a = (await search(client, guest_h, strategy="mysql", **q)).json()
    b = (await search(client, guest_h, strategy="mongo", **q)).json()
    assert a["total"] == b["total"]
    assert a["items"] == b["items"]
    assert a["items"] or q.get("page"), f"query {q} matched nothing, so the parity check proves little"


async def test_parity_with_dates(client, guest_h, db):
    pid, host_id, ci, co, _ = await _upcoming_reservation(db)
    q = dict(city=None, check_in=ci.isoformat(), check_out=co.isoformat(), sort="price_asc")
    q = {k: v for k, v in q.items() if v is not None}
    a = (await search(client, guest_h, strategy="mysql", **q)).json()
    b = (await search(client, guest_h, strategy="mongo", **q)).json()
    assert a["total"] == b["total"] and a["items"] == b["items"]
    assert pid not in {i["property_id"] for i in a["items"]}
