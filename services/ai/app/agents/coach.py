"""Travel Coach (PDF 7.1, optional): when no home matches every requirement, suggest what to change.

Run by the chair as a skill (no extra container, no LLM): it is only needed in the no-match case and its answers are
counts the guest can check. Every suggestion says how many homes would then match ALL requirements:
  * nearby dates (3 or 7 days earlier / later, same length of stay)
  * a nearby city (same dates)
  * a higher budget (the lowest nightly price that makes at least one full match appear)
  * dropping one requested amenity or the minimum rating
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.scoring import core

NEARBY = {"San Jose": ["Santa Cruz", "San Francisco", "Oakland"], "San Francisco": ["Oakland", "San Jose"],
          "Oakland": ["San Francisco", "San Jose"], "Santa Cruz": ["San Jose"],
          "Los Angeles": ["San Diego"], "San Diego": ["Los Angeles"]}


def full_matches(pool: list[core.Prop], req: dict[str, Any]) -> list[core.Prop]:
    return [p for p in core.candidates(pool, req) if not core.soft_constraint_misses(p, req)]


async def suggest(req: dict[str, Any], load_pool, limit: int = 4) -> list[dict[str, Any]]:
    """`load_pool(check_in, check_out)` is dal.load_pool (injected so the logic is unit-testable)."""
    out: list[dict[str, Any]] = []
    ci, co = date.fromisoformat(req["check_in"]), date.fromisoformat(req["check_out"])
    for shift in (-3, 3, -7, 7):
        a, b = ci + timedelta(days=shift), co + timedelta(days=shift)
        if a <= date.today():
            continue
        n = len(full_matches(await load_pool(a.isoformat(), b.isoformat()), {**req, "check_in": a.isoformat(),
                                                                              "check_out": b.isoformat()}))
        if n:
            out.append({"kind": "dates", "change": {"check_in": a.isoformat(), "check_out": b.isoformat()},
                        "text": f"Shift your stay {abs(shift)} days {'earlier' if shift < 0 else 'later'} "
                                f"({a:%b %d} to {b:%b %d})", "matches": n})
    pool = await load_pool(req["check_in"], req["check_out"])
    for city in NEARBY.get(req.get("city") or "", []):
        n = len(full_matches(pool, {**req, "city": city}))
        if n:
            out.append({"kind": "city", "change": {"city": city}, "text": f"Stay in nearby {city}", "matches": n})
    if req.get("max_nightly_price"):
        no_budget = {**req, "max_nightly_price": None}
        prices = sorted(p.nightly_price for p in full_matches(pool, no_budget))
        if prices:
            need = int(prices[0]) + 1
            out.append({"kind": "budget", "change": {"max_nightly_price": need},
                        "text": f"Raise your budget to ${need}/night",
                        "matches": len([x for x in prices if x <= need])})
    for a in req.get("required_amenities") or []:
        relaxed = {**req, "required_amenities": [x for x in req["required_amenities"] if x != a]}
        n = len(full_matches(pool, relaxed))
        if n:
            out.append({"kind": "amenity", "change": {"drop_amenity": a}, "text": f"Skip '{a.replace('_', ' ')}'",
                        "matches": n})
    if req.get("min_rating"):
        n = len(full_matches(pool, {**req, "min_rating": None}))
        if n:
            out.append({"kind": "rating", "change": {"min_rating": None},
                        "text": f"Accept homes rated below {req['min_rating']}", "matches": n})
    return sorted(out, key=lambda s: -s["matches"])[:limit]
