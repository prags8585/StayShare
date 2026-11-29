"""Writes eval/requests.json: the fixed 50-request benchmark (PDF 7.3.1) against property pool seed-v1.

Deterministic: re-running it gives the same file. 6 purposes (business, family, couple, budget, group, pet) x 6 cities,
with dates spread over Dec 2026 - Mar 2027 so availability matters. Run: python eval/make_requests.py
"""

import json
from datetime import date, timedelta
from pathlib import Path

CITIES = ["San Jose", "San Francisco", "Oakland", "Santa Cruz", "Los Angeles", "San Diego"]
TEMPLATES = {
    "business": [
        "Business trip to {city}, {n} nights for 1 person, need wifi and a workspace, under ${p} per night",
        "Work trip in {city} for {n} nights, solo, quiet place with a desk and wifi, max ${p}",
    ],
    "family": [
        "Family trip to {city} for 4 people, {n} nights, under ${p} a night, with a kitchen and a washer",
        "Family of 5 visiting {city} for {n} nights, need parking and a kitchen, budget ${p} per night",
    ],
    "couple": [
        "Romantic {n}-night getaway in {city} for a couple, rating 4.5 or higher, under ${p} per night",
        "Anniversary weekend in {city} for two people, hot tub would be great, under ${p}",
    ],
    "budget": [
        "Cheap stay in {city} for a student, {n} nights, under ${p} per night, wifi needed",
        "Budget trip to {city}, 2 guests, {n} nights, cheapest decent place under ${p}",
    ],
    "group": [
        "Group of 6 friends in {city} for {n} nights, need parking, under ${p} per night",
        "Team offsite in {city} for 8 people, {n} nights, wifi and a workspace, under ${p}",
    ],
    "pet": [
        "Pet friendly place in {city} for 2 people and our dog, {n} nights, under ${p} per night",
        "Traveling with a cat to {city}, 2 guests, {n} nights, pet friendly with a washer, max ${p}",
    ],
}
PRICE = {"business": 300, "family": 400, "couple": 280, "budget": 120, "group": 600, "pet": 250}
# ground truth per template (purpose, variant): guests, amenities, min rating, whether nights is fixed (weekend = 2)
TRUTH = {
    ("business", 0): (1, ["wifi", "workspace"], None, None), ("business", 1): (1, ["wifi", "workspace"], None, None),
    ("family", 0): (4, ["kitchen", "washer"], None, None), ("family", 1): (5, ["kitchen", "parking"], None, None),
    ("couple", 0): (2, [], 4.5, None), ("couple", 1): (2, ["hot_tub"], None, 2),
    ("budget", 0): (1, ["wifi"], None, None), ("budget", 1): (2, [], None, None),
    ("group", 0): (6, ["parking"], None, None), ("group", 1): (8, ["wifi", "workspace"], None, None),
    ("pet", 0): (2, ["pet_friendly"], None, None), ("pet", 1): (2, ["pet_friendly", "washer"], None, None),
}

out = []
start = date(2026, 12, 7)
i = 0
purposes = list(TEMPLATES)
while len(out) < 50:
    purpose = purposes[i % len(purposes)]
    city = CITIES[(i * 5 + i // 6) % len(CITIES)]
    variant = (i // len(purposes)) % 2
    tmpl = TEMPLATES[purpose][variant]
    nights = 2 + (i % 3)
    price = PRICE[purpose] + 25 * (i % 3)
    text = tmpl.format(city=city, n=nights, p=price)
    guests, amen, rating, fixed_nights = TRUTH[(purpose, variant)]
    out.append({"request_id": f"R{len(out) + 1:02d}", "purpose": purpose, "city": city, "request_text": text,
                "check_in": (start + timedelta(days=3 * i)).isoformat(), "property_pool": "seed-v1",
                "truth": {"city": city, "nights": fixed_nights or nights, "guests": guests,
                          "max_nightly_price": float(price), "required_amenities": sorted(amen),
                          "min_rating": rating}})
    i += 1

path = Path(__file__).parent / "requests.json"
path.write_text(json.dumps(out, indent=1) + "\n")
print(f"wrote {len(out)} requests to {path}: purposes {sorted({r['purpose'] for r in out})}")
