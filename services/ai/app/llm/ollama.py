"""Ollama client (main.md Phase 5: temperature 0, seed 42, JSON-schema format, LLM_TIMEOUT_S, 1 retry).

Used only for language tasks (parsing free text, writing explanations). Every caller has a deterministic fallback,
so a missing model, a slow laptop or malformed JSON never stops a debate: `generate_json` and `generate_text` return
None and the caller records which method it used (parser_method = llm | regex).
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import httpx

from stayshare_common.config import get_settings

log = logging.getLogger("ai.llm")


async def record_call(model: str, purpose: str, ms: float, ok: bool, tag: str | None) -> None:
    """One row per real LLM call (Mongo ai_llm_calls): the source of the model-call and cost numbers (slide 6)."""
    try:
        from stayshare_common.db import get_mongo_db
        from stayshare_common.timeutil import utcnow

        await get_mongo_db().ai_llm_calls.insert_one({"model": model, "purpose": purpose, "ms": round(ms, 1),
                                                      "ok": ok, "tag": tag, "at": utcnow()})
    except Exception as e:  # noqa: BLE001 - accounting must never break a request
        log.debug("could not record llm call: %s", e)


async def record_outcome(stage: str, source: str, tag: str | None) -> None:
    """One row per parse / explanation done under a perf tag (Mongo ai_perf_events): where the answer came from,
    "cache" (semantic cache hit), "llm" (a model answered) or "fallback" (regex parse / template). Slides 5-6."""
    if not tag:
        return
    try:
        from stayshare_common.db import get_mongo_db
        from stayshare_common.timeutil import utcnow

        await get_mongo_db().ai_perf_events.insert_one({"stage": stage, "source": source, "tag": tag,
                                                        "at": utcnow()})
    except Exception as e:  # noqa: BLE001 - accounting must never break a request
        log.debug("could not record outcome: %s", e)


async def _chat(messages: list[dict[str, str]], fmt: Any, timeout_s: float,
                max_tokens: int | None = None, model: str | None = None, purpose: str = "other",
                tag: str | None = None) -> str | None:
    s = get_settings()
    model = model or s.ollama_model
    body: dict[str, Any] = {"model": model, "messages": messages, "stream": False,
                            "think": False,  # reasoning models (qwen3): answer directly, no hidden chain
                            "options": {"temperature": 0, "seed": 42}}
    if max_tokens:
        body["options"]["num_predict"] = max_tokens
    if fmt is not None:
        body["format"] = fmt
    for attempt in (1, 2):  # one retry
        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=timeout_s) as http:
                r = await http.post(f"{s.ollama_url.rstrip('/')}/api/chat", json=body)
            if r.status_code == 400 and "think" in r.text and "think" in body:
                body.pop("think")  # older Ollama or a model without a thinking switch
                continue
            r.raise_for_status()
            content = (r.json().get("message") or {}).get("content", "")
            ms = (time.perf_counter() - t0) * 1000
            log.info("llm %s answered in %.0f ms", model, ms)
            await record_call(model, purpose, ms, True, tag)
            return content
        except (httpx.HTTPError, ValueError) as e:
            log.warning("llm call failed (attempt %d): %s", attempt, type(e).__name__ + (f": {e}" if str(e) else ""))
            await record_call(model, purpose, (time.perf_counter() - t0) * 1000, False, tag)
            if isinstance(e, httpx.TimeoutException):
                break  # a retry after a timeout would only blow the caller's deadline
    return None


async def generate_json(system: str, user: str, schema: dict[str, Any], timeout_s: float | None = None,
                        max_tokens: int | None = None, model: str | None = None, purpose: str = "other",
                        tag: str | None = None) -> dict[str, Any] | None:
    content = await _chat([{"role": "system", "content": system}, {"role": "user", "content": user}], schema,
                          timeout_s or get_settings().llm_timeout_s, max_tokens, model, purpose, tag)
    if not content:
        return None
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        log.warning("llm returned invalid JSON: %.120s", content)
        return None
    return data if isinstance(data, dict) else None


async def generate_text(system: str, user: str, timeout_s: float | None = None) -> str | None:
    content = await _chat([{"role": "system", "content": system}, {"role": "user", "content": user}], None,
                          timeout_s or get_settings().llm_timeout_s)
    if not content:
        return None
    # strip a reasoning block if the model emitted one anyway
    if "</think>" in content:
        content = content.split("</think>", 1)[1]
    return content.strip() or None
