"""Guest Request Parser (PDF 7.1): free text -> structured requirements, published to ai.parsed.

LLM first (JSON-schema output, temperature 0), validated field by field; anything the LLM gets wrong or leaves out is
filled by a deterministic regex parser, which is also the full fallback when the LLM is down or times out.
`parser_method` records which one produced the result so the benchmark can compare them.
"""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Any

from app.agents import base
from app.llm import router, semantic_cache
from app.llm.ollama import generate_json, record_outcome
from stayshare_common.envelope import Envelope
from stayshare_common.topics import Topics

log = logging.getLogger("ai.parser")

CITIES = ["San Jose", "San Francisco", "Oakland", "Santa Cruz", "Los Angeles", "San Diego"]
CITY_ALIASES = {"sf": "San Francisco", "la": "Los Angeles", "sj": "San Jose", "frisco": "San Francisco"}
AMENITIES = ["wifi", "kitchen", "parking", "washer", "dryer", "air_conditioning", "heating", "pool", "hot_tub",
             "gym", "tv", "workspace", "pet_friendly", "ev_charger", "self_check_in"]
AMENITY_WORDS = {
    "wifi": ["wifi", "wi-fi", "internet"], "kitchen": ["kitchen", "cook"], "parking": ["parking", "park the car"],
    "washer": ["washer", "laundry", "washing machine"], "dryer": ["dryer"],
    "air_conditioning": ["air conditioning", "a/c", " ac ", "aircon"], "heating": ["heating", "heater"],
    "pool": ["pool"], "hot_tub": ["hot tub", "jacuzzi"], "gym": ["gym", "fitness"], "tv": [" tv", "television"],
    "workspace": ["workspace", "desk", "work from"], "pet_friendly": ["pet", "dog", "cat"],
    "ev_charger": ["ev charger", "electric car", "ev charging"], "self_check_in": ["self check-in", "self check in",
                                                                                   "keypad", "late arrival"],
}
TYPES = {"APARTMENT": ["apartment", "flat"], "HOUSE": ["house", "home"], "CONDO": ["condo"], "CABIN": ["cabin"],
         "VILLA": ["villa"], "PRIVATE_ROOM": ["private room", "room in"]}
PURPOSES = {"business": ["business", "work trip", "conference", "meetings"],
            "family": ["family", "kids", "children"], "couple": ["couple", "romantic", "anniversary", "honeymoon"],
            "budget": ["budget", "cheap", "student", "affordable"], "group": ["group", "friends", "team"],
            "pet": ["pet", "dog", "cat"]}
NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
           "ten": 10, "a": 1, "a couple of": 2, "couple": 2}
_NUM = r"(\d+|one|two|three|four|five|six|seven|eight|nine|ten)"

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "city": {"type": ["string", "null"], "enum": CITIES + [None]},
        "nights": {"type": ["integer", "null"]}, "guests": {"type": ["integer", "null"]},
        "max_nightly_price": {"type": ["number", "null"]},
        "required_amenities": {"type": "array", "items": {"type": "string", "enum": AMENITIES}},
        "min_rating": {"type": ["number", "null"]},
        "property_types": {"type": "array", "items": {"type": "string", "enum": list(TYPES)}},
        "purpose": {"type": ["string", "null"], "enum": list(PURPOSES) + ["leisure", None]},
    },
    "required": ["city", "nights", "guests", "max_nightly_price", "required_amenities", "min_rating",
                 "property_types", "purpose"],
}
SYSTEM = ("You extract booking requirements from a guest's message for a rental site in California. Return only "
          "JSON for the schema. Use null when the guest did not say. Prices are per night in USD. Do not invent "
          "amenities the guest did not ask for.")


def _num(word: str) -> int:
    return int(word) if word.isdigit() else NUMBERS.get(word.lower(), 0)


def regex_parse(text_in: str) -> dict[str, Any]:
    t = f" {text_in.lower()} "
    out: dict[str, Any] = {"city": None, "nights": None, "guests": None, "max_nightly_price": None,
                           "required_amenities": [], "min_rating": None, "property_types": [], "purpose": None}
    for c in CITIES:
        if c.lower() in t:
            out["city"] = c
            break
    else:
        for alias, c in CITY_ALIASES.items():
            if re.search(rf"\b{alias}\b", t):
                out["city"] = c
                break
    if m := re.search(rf"{_NUM}[\s-]*nights?", t):
        out["nights"] = _num(m.group(1))
    elif "weekend" in t:
        out["nights"] = 2
    elif m := re.search(rf"{_NUM}[\s-]*weeks?", t):
        out["nights"] = 7 * _num(m.group(1))
    if m := re.search(rf"(?:party of|group of|family of)\s+{_NUM}", t):
        out["guests"] = _num(m.group(1))
    elif m := re.search(rf"{_NUM}\s+(?:people|persons|guests|adults|of us)", t):
        out["guests"] = _num(m.group(1))
    elif "couple" in t or "my partner" in t or "my wife" in t or "my husband" in t:
        out["guests"] = 2
    elif re.search(r"\b(solo|myself|just me|alone)\b", t):
        out["guests"] = 1
    if m := re.search(r"(?:under|below|less than|max(?:imum)?|up to|budget(?: of)?|at most)\s*\$?\s*(\d+)", t):
        out["max_nightly_price"] = float(m.group(1))
    elif m := re.search(r"\$\s*(\d+)\s*(?:/|per|a)\s*night", t):
        out["max_nightly_price"] = float(m.group(1))
    if m := re.search(r"(?:rating|rated|stars?)\D{0,15}(\d(?:\.\d)?)|(\d(?:\.\d)?)\s*(?:\+|stars?|or (?:higher|more|"
                      r"better))", t):
        val = float(m.group(1) or m.group(2))
        if 1 <= val <= 5:
            out["min_rating"] = val
    out["required_amenities"] = sorted(a for a, words in AMENITY_WORDS.items() if any(w in t for w in words))
    out["property_types"] = sorted(k for k, words in TYPES.items() if any(re.search(rf"\b{w}s?\b", t) for w in words)
                                   and not (k == "HOUSE" and "house" not in t))
    for p, words in PURPOSES.items():
        if any(w in t for w in words):
            out["purpose"] = p
            break
    if out["guests"] is None and out["purpose"] == "couple":
        out["guests"] = 2
    return out


def _clean_llm(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    if not raw:
        return None
    out: dict[str, Any] = {}
    out["city"] = raw.get("city") if raw.get("city") in CITIES else None
    for k, lo, hi in (("nights", 1, 60), ("guests", 1, 50)):
        v = raw.get(k)
        out[k] = int(v) if isinstance(v, int | float) and lo <= v <= hi else None
    v = raw.get("max_nightly_price")
    out["max_nightly_price"] = float(v) if isinstance(v, int | float) and 10 <= v <= 100000 else None
    v = raw.get("min_rating")
    out["min_rating"] = float(v) if isinstance(v, int | float) and 1 <= v <= 5 else None
    out["required_amenities"] = sorted({a for a in raw.get("required_amenities") or [] if a in AMENITIES})
    out["property_types"] = sorted({t for t in raw.get("property_types") or [] if t in TYPES})
    out["purpose"] = raw.get("purpose") if raw.get("purpose") in list(PURPOSES) + ["leisure"] else None
    return out


def merge(llm: dict[str, Any] | None, rx: dict[str, Any]) -> tuple[dict[str, Any], str, float]:
    """LLM values win when valid; regex fills the gaps. Returns (requirements, method, confidence)."""
    keys = ["city", "nights", "guests", "max_nightly_price", "min_rating", "purpose"]
    if llm is None:
        found = sum(rx[k] is not None for k in keys)
        return rx, "regex", round(0.4 + 0.5 * found / len(keys), 2)
    out = dict(llm)
    filled = 0
    for k in keys:
        if out.get(k) is None and rx.get(k) is not None:
            out[k] = rx[k]
            filled += 1
    # Hard constraints that narrow the pool only come from words the guest actually wrote: in testing the LLM
    # "helpfully" added property types and amenities that were never asked for, which silently shrank the pool.
    out["required_amenities"] = rx["required_amenities"]
    out["property_types"] = rx["property_types"]
    found = sum(out[k] is not None for k in keys)
    return out, "llm", round(min(0.95, 0.55 + 0.4 * found / len(keys) - 0.03 * filled), 2)


def resolve_dates(req: dict[str, Any], check_in: str | None, check_out: str | None,
                  today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    nights = req.get("nights")
    if check_in and check_out:
        ci, co = date.fromisoformat(check_in), date.fromisoformat(check_out)
    elif check_in:
        ci = date.fromisoformat(check_in)
        co = ci + timedelta(days=nights or 2)
    else:
        ci = today + timedelta(days=14)
        co = ci + timedelta(days=nights or 2)
    return {**req, "check_in": ci.isoformat(), "check_out": co.isoformat(), "nights": (co - ci).days,
            "guests": req.get("guests") or 1}


async def parse(request_text: str, check_in: str | None, check_out: str | None, use_llm: bool = True,
                perf: dict[str, Any] | None = None, meta: dict[str, Any] | None = None
                ) -> tuple[dict[str, Any], str, float]:
    """`perf` (presentation slides 5-6) = {"semantic_cache": bool, "routing": bool, "tag": str}: reuse a cached LLM
    parse for a semantically equal request, and/or route simple requests to the small model. Without `perf` the
    service model (OLLAMA_MODEL) is used as before. `meta` receives what happened (cache hit, model, tier)."""
    meta = meta if meta is not None else {}
    rx = regex_parse(request_text)
    llm = None
    if use_llm:
        raw, source = None, "llm"
        if perf and perf.get("semantic_cache"):
            raw, info = await semantic_cache.lookup("parse", request_text)
            meta["cache"] = info
            source = "cache" if raw is not None else "llm"
        if raw is None:
            model = None
            if perf is not None:
                tier, why = router.route_parse(request_text, rx) if perf.get("routing") else ("frontier", "no routing")
                model = router.models()[tier]
                meta.update(tier=tier, route_reason=why, model=model)
            raw = await generate_json(SYSTEM, request_text, SCHEMA, model=model, purpose="parse",
                                      tag=(perf or {}).get("tag"))
            if raw is not None and perf and perf.get("semantic_cache"):
                await semantic_cache.store("parse", request_text, raw)
        llm = _clean_llm(raw)
        await record_outcome("parse", source if llm else "fallback", (perf or {}).get("tag"))
    req, method, conf = merge(llm, rx)
    return resolve_dates(req, check_in, check_out), method, conf


async def handle(env: Envelope) -> str:
    p = env.payload
    why = await base.stale(p["task_id"])
    if why:
        log.info("skipping parse for %s: %s", p["task_id"], why)
        return f"STALE_SKIPPED:{why}"
    debug = p.get("debug") or {}
    meta: dict[str, Any] = {}
    req, method, conf = await parse(p["request_text"], p.get("check_in"), p.get("check_out"),
                                    use_llm=not debug.get("no_llm"), perf=p.get("perf"), meta=meta)
    await base.publish("parser", Topics.AI_PARSED, p["task_id"], env.trace_id, {
        "task_id": p["task_id"], "requirements": req, "parser_method": method, "confidence": conf,
        # pass-through so the analysis agents (which only consume ai.parsed) know versions and debug faults
        "agent_versions": p.get("agent_versions", {}), "debug": debug, "property_pool": p.get("property_pool"),
        "perf": p.get("perf"), "parse_meta": meta,
    })
    return f"PARSED:{method}"
