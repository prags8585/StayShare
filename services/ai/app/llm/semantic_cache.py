"""Semantic cache for LLM answers (presentation slides 5-6: "semantic caching").

A request whose text means the same as one already answered reuses that answer instead of calling the LLM again.

Similarity: a local lexical embedding (hashed character trigrams + word unigrams and bigrams, L2-normalised, cosine).
The local Ollama build has no embedding endpoint, so this is not a neural embedding; it catches paraphrases such as
"2-night stay in San Jose below $250" vs "two nights in San Jose under $250" (numbers are normalised first).

Safety guard: a cached answer is only reused when the request's ENTITIES match exactly: the same city, the same
numbers (budget, guests, nights, rating), the same requested amenities and property types. Lexically,
"San Jose under $250" and "San Jose under $300" are almost the same text; without the guard the cache would hand
back the wrong budget.

Shared by every process through Mongo `ai_semantic_cache` (kind, key, vec, entities, value, hits); each process keeps an
in-memory copy refreshed every few seconds.
"""

from __future__ import annotations

import hashlib
import math
import re
import time
from typing import Any

from stayshare_common.db import get_mongo_db
from stayshare_common.timeutil import utcnow

DIM = 2048
# Measured on eval/requests.json (2026-11-28): simple paraphrases score 0.88-0.90, a heavier paraphrase 0.815, but
# requests with a DIFFERENT city/budget/amenities reach 0.935. So the threshold alone is unsafe; the entity guard is
# what makes reuse correct, and 0.80 is chosen to catch paraphrases once the guard holds.
THRESHOLD = 0.80
WORDS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
         "couple": "2", "weekend": "2 nights", "below": "under", "less than": "under", "max": "under",
         "at most": "under", "guests": "people", "persons": "people", "adults": "people", "dollars": "",
         "per night": "night", "a night": "night", "/night": "night"}
CITIES = ["san jose", "san francisco", "oakland", "santa cruz", "los angeles", "san diego"]
_mem: dict[str, tuple[float, list[dict[str, Any]]]] = {}
REFRESH_S = 3.0


def normalize(text: str) -> str:
    t = text.lower().replace("-", " ")
    for k, v in WORDS.items():
        t = re.sub(rf"\b{re.escape(k)}\b", v, t)
    t = re.sub(r"\$\s*", "", t)
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9. ]", " ", t)).strip()


def entities(text: str) -> dict[str, Any]:
    """Everything that changes the answer: city, every number, requested amenities and property types."""
    from app.agents.parser import regex_parse  # lazy: the parser imports this module

    t = normalize(text)
    city = next((c for c in CITIES if c in t), None)
    nums = sorted(set(re.findall(r"\d+(?:\.\d+)?", t)))
    rx = regex_parse(text)
    return {"city": city, "numbers": nums, "amenities": rx["required_amenities"], "types": rx["property_types"]}


def embed(text: str) -> list[float]:
    t = normalize(text)
    v = [0.0] * DIM
    words = t.split()
    feats = [t[i:i + 3] for i in range(max(0, len(t) - 2))] + words + [" ".join(p) for p in zip(words, words[1:],
                                                                                             strict=False)]
    for f in feats:
        h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=4).digest(), "little")
        v[h % DIM] += 1.0 if " " not in f else 2.0  # bigrams count double: word order carries meaning
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def _coll():
    return get_mongo_db().ai_semantic_cache


async def _entries(kind: str) -> list[dict[str, Any]]:
    now = time.monotonic()
    cached = _mem.get(kind)
    if cached and now - cached[0] < REFRESH_S:
        return cached[1]
    rows = [d async for d in _coll().find({"kind": kind}, {"_id": 0})]
    _mem[kind] = (now, rows)
    return rows


async def lookup(kind: str, text: str) -> tuple[Any | None, dict[str, Any]]:
    """(value or None, info{hit, similarity, matched_key}). Exact key first, then nearest neighbour + entity guard."""
    key = normalize(text)
    ents = entities(text)
    rows = await _entries(kind)
    exact = next((r for r in rows if r["key"] == key), None)
    if exact:
        await _coll().update_one({"kind": kind, "key": key}, {"$inc": {"hits": 1}})
        return exact["value"], {"hit": True, "similarity": 1.0, "matched_key": key}
    if not rows:
        return None, {"hit": False, "similarity": None}
    vec = embed(text)
    best, sim = None, -1.0
    for r in rows:
        if r["entities"] != ents:
            continue  # the guard: never reuse an answer for another city or other numbers
        s = cosine(vec, r["vec"])
        if s > sim:
            best, sim = r, s
    if best is not None and sim >= THRESHOLD:
        await _coll().update_one({"kind": kind, "key": best["key"]}, {"$inc": {"hits": 1}})
        return best["value"], {"hit": True, "similarity": round(sim, 3), "matched_key": best["key"]}
    return None, {"hit": False, "similarity": round(sim, 3) if best else None}


async def store(kind: str, text: str, value: Any) -> None:
    key = normalize(text)
    doc = {"kind": kind, "key": key, "vec": embed(text), "entities": entities(text), "value": value, "hits": 0,
           "created_at": utcnow()}
    await _coll().update_one({"kind": kind, "key": key}, {"$setOnInsert": doc}, upsert=True)
    rows = _mem.get(kind, (0.0, []))[1]
    if all(r["key"] != key for r in rows):
        rows.append(doc)


async def clear(kind: str | None = None) -> int:
    _mem.clear()
    return (await _coll().delete_many({"kind": kind} if kind else {})).deleted_count
