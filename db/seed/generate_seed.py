"""Deterministic seed generator for StayShare (main.md Section 7.5).

Writes JSON files to db/seed/data/. Same input -> same output (random.seed(42), fixed anchor date),
so the benchmark property pool "seed-v1" never changes. Do not edit the generator after Oct 24 2026
without a contract PR.

    python db/seed/generate_seed.py          # regenerate data/*.json
"""

from __future__ import annotations

import json
import random
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

SEED = 42
POOL_ID = "seed-v1"
ANCHOR = date(2026, 10, 26)  # "today" for the seed; past stays end before it, upcoming start after it
OUT = Path(__file__).parent / "data"

rng = random.Random(SEED)


def new_uuid() -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


CITIES = {
    "San Jose": dict(state="CA", lat=37.3382, lng=-121.8863, price=1.0,
                     hoods=["Downtown", "Willow Glen", "Japantown", "Rose Garden", "Almaden", "Santana Row"]),
    "San Francisco": dict(state="CA", lat=37.7749, lng=-122.4194, price=1.6,
                          hoods=["Mission", "SoMa", "Nob Hill", "Sunset", "Marina", "Haight-Ashbury"]),
    "Oakland": dict(state="CA", lat=37.8044, lng=-122.2712, price=0.9,
                    hoods=["Rockridge", "Temescal", "Lake Merritt", "Jack London", "Montclair", "Uptown"]),
    "Santa Cruz": dict(state="CA", lat=36.9741, lng=-122.0308, price=1.1,
                       hoods=["Seabright", "Westside", "Downtown", "Pleasure Point", "Harbor", "Eastside"]),
    "Los Angeles": dict(state="CA", lat=34.0522, lng=-118.2437, price=1.3,
                        hoods=["Santa Monica", "Silver Lake", "Hollywood", "Venice", "Downtown", "Koreatown"]),
    "San Diego": dict(state="CA", lat=32.7157, lng=-117.1611, price=1.15,
                      hoods=["Gaslamp", "La Jolla", "North Park", "Pacific Beach", "Little Italy", "Ocean Beach"]),
}
CITY_NAMES = list(CITIES)

TYPES = {
    # type: (base price, capacity range, bedrooms range, weight)
    "APARTMENT": (140, (2, 4), (1, 2), 30),
    "CONDO": (170, (2, 5), (1, 3), 20),
    "HOUSE": (260, (4, 10), (2, 5), 20),
    "PRIVATE_ROOM": (75, (1, 2), (1, 1), 15),
    "CABIN": (190, (2, 6), (1, 3), 8),
    "VILLA": (480, (6, 12), (3, 6), 7),
}
AMENITIES = ["wifi", "kitchen", "parking", "washer", "dryer", "air_conditioning", "heating", "pool",
             "hot_tub", "gym", "pet_friendly", "workspace", "tv", "ev_charger", "self_check_in"]
AMENITY_P = {"wifi": 0.95, "kitchen": 0.7, "parking": 0.55, "washer": 0.5, "dryer": 0.45,
             "air_conditioning": 0.5, "heating": 0.85, "pool": 0.12, "hot_tub": 0.12, "gym": 0.1,
             "pet_friendly": 0.25, "workspace": 0.45, "tv": 0.75, "ev_charger": 0.12, "self_check_in": 0.5}
ADJ = ["Sunny", "Cozy", "Modern", "Bright", "Quiet", "Charming", "Spacious", "Stylish", "Classic", "Airy"]
FIRST = ["Alex", "Priya", "Jordan", "Mei", "Carlos", "Aisha", "Sam", "Elena", "Ravi", "Hannah", "Diego",
         "Yuki", "Omar", "Grace", "Liam", "Sofia", "Noah", "Ananya", "Mateo", "Chloe", "Arjun", "Zoe"]
LAST = ["Patel", "Nguyen", "Garcia", "Kim", "Smith", "Chen", "Johnson", "Singh", "Lopez", "Brown",
        "Wang", "Davis", "Martinez", "Lee", "Khan", "Wilson", "Rao", "Clark", "Ito", "Lewis"]

POSITIVE = [
    "Spotless place and the host replied within minutes. Would stay again.",
    "Great location, everything listed was there. Check-in was easy.",
    "Comfortable beds, well-equipped kitchen, very quiet at night.",
    "Exactly like the photos. Host left great local tips.",
    "Clean, bright and close to everything we wanted to see.",
]
MIXED = [
    "Good value overall but the wifi was slow for work calls.",
    "Nice stay, though parking was harder to find than described.",
    "Decent place, a bit noisy on the weekend.",
]
COMPLAINTS = [
    "The apartment was dirty when we arrived and the bathroom was not cleaned.",
    "Kitchen was listed but the stove was broken and pans were missing.",
    "Host did not respond for hours when the door code failed.",
    "Cleanliness was a real problem: stains on sheets and trash left behind.",
    "Parking was listed but there was no parking spot available.",
    "Host cancelled our first booking last minute, second stay was messy.",
]

TODAY = ANCHOR
PAST_START = date(2025, 11, 1)


def money(x: float) -> float:
    return round(x + 1e-9, 2)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000")


def gen_hosts(n=60):
    hosts = []
    for i in range(1, n + 1):
        low_response = i % 12 == 0  # 5 hosts with poor response
        hosts.append(dict(
            host_id=new_uuid(),
            name=f"{rng.choice(FIRST)} {rng.choice(LAST)}",
            email=f"host{i}@stayshare.dev",
            phone=f"+1-408-555-{1000 + i:04d}",
            profile_photo_url=f"https://picsum.photos/seed/host{i}/200",
            verification_status=rng.choices(["VERIFIED", "PENDING", "UNVERIFIED"], [75, 15, 10])[0],
            response_rate=money(rng.uniform(40, 65) if low_response else rng.uniform(85, 100)),
            response_time_minutes=rng.randint(240, 720) if low_response else rng.randint(5, 120),
            host_since=str(date(rng.randint(2012, 2025), rng.randint(1, 12), rng.randint(1, 28))),
            access_level="SUPERHOST" if (i % 7 == 0 and not low_response) else "STANDARD",
        ))
    return hosts


def gen_guests(n=150):
    guests = []
    for i in range(1, n + 1):
        city = rng.choice(CITY_NAMES)
        guests.append(dict(
            guest_id=new_uuid(),
            first_name=rng.choice(FIRST),
            last_name=rng.choice(LAST),
            email=f"guest{i}@stayshare.dev",
            phone=f"+1-650-555-{2000 + i:04d}",
            location=f"{city}, CA",
            profile_photo_url=f"https://picsum.photos/seed/guest{i}/200",
            preferences=dict(
                favorite_cities=rng.sample(CITY_NAMES, 2),
                must_have=rng.sample(["wifi", "kitchen", "parking", "workspace", "pet_friendly"], 2),
                budget_per_night=rng.choice([120, 180, 250, 350, 500]),
            ),
            profile_created_datetime=iso(datetime(2024, 1, 1) + timedelta(days=rng.randint(0, 600))),
        ))
    return guests


def gen_properties(hosts, n=240):
    props, traps = [], {"cleanliness_risk": [], "hidden_gem": [], "popular_expensive": [],
                        "price_outlier": [], "low_response_host": []}
    type_names, type_weights = list(TYPES), [t[3] for t in TYPES.values()]
    low_response_hosts = {h["host_id"] for h in hosts if h["response_rate"] < 70}
    for i in range(n):
        host = hosts[i // 4]
        city = CITY_NAMES[i % len(CITY_NAMES)]
        c = CITIES[city]
        ptype = rng.choices(type_names, type_weights)[0]
        base, cap_r, bed_r, _ = TYPES[ptype]
        bedrooms = rng.randint(*bed_r)
        capacity = max(rng.randint(*cap_r), bedrooms)
        price = base * c["price"] * rng.uniform(0.7, 1.4)
        amen = [a for a in AMENITIES if rng.random() < AMENITY_P[a]]
        if "wifi" not in amen:
            amen.append("wifi")
        hood = rng.choice(c["hoods"])

        # deliberate debate traps (main.md 7.5); index pattern keeps them spread across cities
        slot = i // len(CITY_NAMES)  # 0..39 within each city
        trap = None
        if slot in (3, 17):
            trap = "cleanliness_risk"
            price = min(price, 210) * 0.75  # cheap and attractive on paper
            for a in ("kitchen", "parking"):
                if a not in amen:
                    amen.append(a)
        elif slot in (8, 26):
            trap = "hidden_gem"
        elif slot in (11, 31):
            trap = "popular_expensive"
            price *= 1.6
        elif slot == 21:
            trap = "price_outlier"
            price *= 0.35
        price = money(min(max(price, 60), 900))

        pid = new_uuid()
        lat = c["lat"] + rng.uniform(-0.06, 0.06)
        lng = c["lng"] + rng.uniform(-0.06, 0.06)
        props.append(dict(
            property_id=pid,
            host_id=host["host_id"],
            title=f"{rng.choice(ADJ)} {bedrooms}BR {ptype.replace('_', ' ').title()} in {hood}",
            description=(f"A {ptype.replace('_', ' ').lower()} in {hood}, {city} sleeping {capacity}. "
                         f"Amenities: {', '.join(sorted(amen))}."),
            property_type=ptype,
            address_line=f"{rng.randint(10, 9999)} {rng.choice(['Oak', 'Pine', 'Main', 'Park', 'Bay', 'Hill'])} St",
            neighborhood=hood,
            city=city,
            state=c["state"],
            country="USA",
            latitude=round(lat, 6),
            longitude=round(lng, 6),
            capacity=capacity,
            bedrooms=bedrooms,
            bathrooms=float(max(1.0, round(bedrooms * rng.uniform(0.5, 1.0) * 2) / 2)),
            nightly_price=price,
            cleaning_fee=money(rng.choice([0, 25, 40, 60, 85, 120])),
            status="INACTIVE" if slot == 39 else "ACTIVE",
            amenities=sorted(amen),
            created_datetime=iso(datetime(2024, 6, 1) + timedelta(days=rng.randint(0, 400))),
        ))
        if trap:
            traps[trap].append(pid)
        if host["host_id"] in low_response_hosts:
            traps["low_response_host"].append(pid)
    return props, traps


def overlap(a_in, a_out, b_in, b_out):
    return a_in < b_out and b_in < a_out


def gen_reservations(props, guests, hosts, traps):
    res = []
    hidden = set(traps["hidden_gem"])
    risky = set(traps["cleanliness_risk"])
    popular = set(traps["popular_expensive"])
    for p in props:
        if p["status"] != "ACTIVE":
            continue
        n_past = rng.randint(1, 2) if p["property_id"] in hidden else (
            rng.randint(6, 8) if p["property_id"] in popular else rng.randint(2, 5))
        taken: list[tuple[date, date]] = []

        def place(start_lo: date, start_hi: date, nights: int):
            for _ in range(30):
                ci = start_lo + timedelta(days=rng.randint(0, (start_hi - start_lo).days))
                co = ci + timedelta(days=nights)
                if all(not overlap(ci, co, a, b) for a, b in taken):
                    taken.append((ci, co))
                    return ci, co
            return None

        def make(ci, co, status, cancel_reason=None):
            g = rng.choice(guests)
            nights = (co - ci).days
            subtotal = money(nights * p["nightly_price"])
            service_fee = money(0.10 * subtotal)
            total = money(subtotal + p["cleaning_fee"] + service_fee)
            booked = datetime.combine(ci, datetime.min.time()) - timedelta(days=rng.randint(3, 60))
            rid = new_uuid()
            res.append(dict(
                reservation_id=rid, property_id=p["property_id"], guest_id=g["guest_id"],
                host_id=p["host_id"], check_in=str(ci), check_out=str(co),
                guest_count=rng.randint(1, p["capacity"]),
                nightly_price=p["nightly_price"], cleaning_fee=p["cleaning_fee"], total_price=total,
                price_breakdown=dict(nights=nights, nightly_price=p["nightly_price"], subtotal=subtotal,
                                     cleaning_fee=p["cleaning_fee"], service_fee=service_fee, total=total),
                booking_datetime=iso(booked), status=status, hold_expires_at=None,
                cancellation_reason=cancel_reason, guest_message=None,
                idempotency_key=f"seed:{rid}", trace_id=new_uuid(),
            ))

        for _ in range(n_past):
            slot = place(PAST_START, TODAY - timedelta(days=8), rng.randint(1, 6))
            if slot:
                make(*slot, "COMPLETED")
        # cancellations: risky properties get host cancellations
        n_cancel = 2 if p["property_id"] in risky else (1 if rng.random() < 0.3 else 0)
        for _ in range(n_cancel):
            slot = place(PAST_START, TODAY - timedelta(days=8), rng.randint(1, 4))
            if slot:
                by_host = p["property_id"] in risky or rng.random() < 0.3
                reason = "Host cancelled: unit not ready" if by_host else "Guest cancelled: plans changed"
                taken.pop()  # cancelled stays do not hold dates
                make(*slot, "CANCELLED", reason)
        # upcoming confirmed stays (Nov 2026 - Jan 2027) so availability search has conflicts
        if rng.random() < 0.25:
            slot = place(TODAY + timedelta(days=7), date(2027, 1, 20), rng.randint(2, 5))
            if slot:
                make(*slot, "CONFIRMED")
    return res


def gen_reviews(props, reservations, traps):
    by_prop = {p["property_id"]: p for p in props}
    risky = set(traps["cleanliness_risk"])
    hidden = set(traps["hidden_gem"])
    reviews = []
    for r in reservations:
        if r["status"] != "COMPLETED":
            continue
        pid = r["property_id"]
        recent = date.fromisoformat(r["check_out"]) > TODAY - timedelta(days=150)
        if pid in hidden:
            rating, text = 5, rng.choice(POSITIVE)
        elif pid in risky and recent:
            rating, text = rng.choice([1, 2, 3]), rng.choice(COMPLAINTS)
        elif pid in risky:
            rating, text = rng.choice([4, 5]), rng.choice(POSITIVE)
        else:
            if rng.random() > 0.85:  # not every stay is reviewed
                continue
            roll = rng.random()
            if roll < 0.7:
                rating, text = rng.choice([4, 5, 5]), rng.choice(POSITIVE)
            elif roll < 0.93:
                rating, text = rng.choice([3, 4]), rng.choice(MIXED)
            else:
                rating, text = rng.choice([1, 2]), rng.choice(COMPLAINTS)
        created = datetime.combine(date.fromisoformat(r["check_out"]), datetime.min.time()) + timedelta(
            days=rng.randint(1, 6), hours=rng.randint(8, 20))
        response = None
        if rng.random() < 0.4:
            response = "Thanks for staying with us!" if rating >= 4 else "Sorry about that, we have fixed it."
        reviews.append(dict(
            review_id=new_uuid(), reservation_id=r["reservation_id"], property_id=pid,
            guest_id=r["guest_id"], host_id=by_prop[pid]["host_id"], rating=rating, review_text=text,
            created_datetime=created.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            response_text=response, response_datetime=None, trace_id=r["trace_id"],
        ))
    # roll ratings up into properties
    agg: dict[str, list[int]] = {}
    for rv in reviews:
        agg.setdefault(rv["property_id"], []).append(rv["rating"])
    for p in props:
        rs = agg.get(p["property_id"], [])
        p["review_count"] = len(rs)
        p["rating"] = round(sum(rs) / len(rs), 2) if rs else None
    return reviews


def gen_blocks(props):
    blocks = []
    for p in props:
        if p["status"] == "ACTIVE" and rng.random() < 0.2:
            start = TODAY + timedelta(days=rng.randint(10, 80))
            blocks.append(dict(
                availability_id=new_uuid(), property_id=p["property_id"], start_date=str(start),
                end_date=str(start + timedelta(days=rng.randint(2, 7))), status="BLOCKED",
                source="HOST", note="Owner using the place",
            ))
    return blocks


def gen_saved(guests, props):
    saved, seen = [], set()
    active = [p for p in props if p["status"] == "ACTIVE"]
    for g in guests:
        for p in rng.sample(active, rng.randint(0, 4)):
            if (g["guest_id"], p["property_id"]) not in seen:
                seen.add((g["guest_id"], p["property_id"]))
                saved.append(dict(guest_id=g["guest_id"], property_id=p["property_id"]))
    return saved


def main():
    hosts = gen_hosts()
    guests = gen_guests()
    props, traps = gen_properties(hosts)
    reservations = gen_reservations(props, guests, hosts, traps)
    reviews = gen_reviews(props, reservations, traps)
    blocks = gen_blocks(props)
    saved = gen_saved(guests, props)

    counts_by_guest: dict[str, int] = {}
    for r in reservations:
        if r["status"] in ("COMPLETED", "CONFIRMED"):
            counts_by_guest[r["guest_id"]] = counts_by_guest.get(r["guest_id"], 0) + 1
    saved_by_guest: dict[str, int] = {}
    for s in saved:
        saved_by_guest[s["guest_id"]] = saved_by_guest.get(s["guest_id"], 0) + 1
    for g in guests:
        g["booking_count"] = counts_by_guest.get(g["guest_id"], 0)
        g["saved_properties_count"] = saved_by_guest.get(g["guest_id"], 0)

    OUT.mkdir(parents=True, exist_ok=True)
    files = dict(hosts=hosts, guests=guests, properties=props, reservations=reservations,
                 reviews=reviews, availability_blocks=blocks, saved_properties=saved,
                 traps=dict(pool_id=POOL_ID, anchor_date=str(ANCHOR), **traps))
    for name, data in files.items():
        (OUT / f"{name}.json").write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    summary = {k: len(v) for k, v in files.items() if isinstance(v, list)}
    summary["reservations_by_status"] = {s: sum(r["status"] == s for r in reservations)
                                         for s in ("COMPLETED", "CANCELLED", "CONFIRMED")}
    summary["traps"] = {k: len(v) for k, v in traps.items()}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
