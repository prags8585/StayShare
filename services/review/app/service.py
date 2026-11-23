"""Use cases for review-service: create (one per stay), read, respond. Rules live here, queries in dal.py."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from app import dal, events
from app.schemas import CreateReview, Review
from stayshare_common.auth import Actor
from stayshare_common.db import get_mongo_db
from stayshare_common.errors import ApiError
from stayshare_common.idempotency import MongoHttpIdempotency
from stayshare_common.ids import new_id
from stayshare_common.tracing import current_trace_id, trace_step

REVIEWABLE = ("CONFIRMED", "COMPLETED")
_NS = uuid.UUID("5f0c6f3e-6b0a-4c1e-9d55-2f1a6c0b7a11")


def require_key(key: str | None) -> str:
    if not key or not key.strip() or len(key) > 128:
        raise ApiError(400, "VALIDATION_ERROR", "The Idempotency-Key header is required (1 to 128 characters)")
    return key.strip()


def review_id_for(reservation_id: str) -> str:
    """One review per reservation, so its id can be derived: a retry can never mint a second id."""
    return str(uuid.uuid5(_NS, reservation_id))


def to_api(doc: dict[str, Any]) -> dict[str, Any]:
    """The JSON body for a stored review (also what an HTTP replay returns)."""
    return Review.model_validate(doc).model_dump(mode="json")


async def _announce(kind: str, body: dict[str, Any], actor: Actor) -> None:
    build = events.review_created_event if kind == "created" else events.review_responded_event
    try:
        await events.publish(build(body, actor.actor_id), key=body["property_id"])
    except Exception as e:  # noqa: BLE001
        await trace_step(f"publish review.{kind}", "ERROR", error=str(e), trace_id=body.get("trace_id"))
        raise ApiError(
            503,
            "SERVICE_UNAVAILABLE",
            "The review was saved but could not be announced yet; retry with the same Idempotency-Key",
            {"review_id": body["review_id"]},
        ) from e


async def create(actor: Actor, body: CreateReview, key: str | None) -> tuple[int, dict[str, Any]]:
    key = require_key(key)
    payload = body.model_dump()
    fingerprint = {"actor": actor.actor_id, **payload}
    idem = MongoHttpIdempotency(get_mongo_db())
    replay = await idem.replay_or_none("/reviews/create", key, fingerprint)
    if replay is not None:
        await _announce("created", replay[1], actor)  # repairs a first call that stored the review but lost the event
        return replay

    res = await dal.get_reservation(body.reservation_id)
    if res is None:
        raise ApiError(404, "NOT_FOUND", "Reservation not found", {"reservation_id": body.reservation_id})
    if res["guest_id"] != actor.id:
        raise ApiError(403, "FORBIDDEN", "Only the guest of a stay can review it")
    if res["status"] not in REVIEWABLE:
        raise ApiError(
            422, "UNPROCESSABLE", f"A {res['status']} reservation cannot be reviewed", {"status": res["status"]}
        )
    if res["check_out"] > datetime.now(UTC).date():
        raise ApiError(
            422, "UNPROCESSABLE", "You can review a stay after check-out", {"check_out": res["check_out"].isoformat()}
        )

    trace_id = current_trace_id() or new_id()
    doc = {
        "review_id": review_id_for(body.reservation_id),
        "reservation_id": body.reservation_id,
        "property_id": res["property_id"],
        "guest_id": actor.id,
        "host_id": res["host_id"],
        "rating": body.rating,
        "review_text": body.review_text.strip(),
        "trace_id": trace_id,
        "idempotency_key": key,
    }
    stored = await dal.insert_review(doc)
    if stored is None:
        existing = await dal.get_by_reservation(body.reservation_id)
        same_call = (
            existing is not None
            and existing.get("idempotency_key") == key
            and existing["guest_id"] == actor.id
            and existing["rating"] == body.rating
            and existing["review_text"] == doc["review_text"]
        )
        if not same_call:
            raise ApiError(
                409, "DUPLICATE_REQUEST", "This stay already has a review", {"reservation_id": body.reservation_id}
            )
        stored = existing  # the first call died after the insert and before saving its reply: finish it now
    out = to_api(stored)
    await idem.save("/reviews/create", key, actor.actor_id, fingerprint, 201, out)
    await _announce("created", out, actor)
    await trace_step("create review", "OK", trace_id=out["trace_id"], details={"review_id": out["review_id"]})
    return 201, out


async def enrich(rows: list[dict[str, Any]], guests: bool, titles: bool) -> list[dict[str, Any]]:
    names = await dal.guest_names(sorted({r["guest_id"] for r in rows})) if guests else {}
    props = await dal.property_titles(sorted({r["property_id"] for r in rows})) if titles else {}
    return [{**r, "guest_name": names.get(r["guest_id"]), "property_title": props.get(r["property_id"])} for r in rows]


async def get(review_id: str) -> dict[str, Any]:
    r = await dal.get_by_id(review_id)
    if r is None:
        raise ApiError(404, "NOT_FOUND", "Review not found", {"review_id": review_id})
    return (await enrich([r], True, True))[0]


async def by_reservation(actor: Actor, reservation_id: str) -> dict[str, Any]:
    r = await dal.get_by_reservation(reservation_id)
    if r is None:
        raise ApiError(404, "NOT_FOUND", "No review for this reservation", {"reservation_id": reservation_id})
    if actor.id not in (r["guest_id"], r["host_id"]):
        raise ApiError(403, "FORBIDDEN", "This review belongs to another stay")
    return (await enrich([r], True, True))[0]


async def by_property(property_id: str, page: int, page_size: int) -> dict[str, Any]:
    items, total, avg = await dal.by_property(property_id, page, page_size)
    return {
        "items": await enrich(items, True, False),
        "total": total,
        "page": page,
        "page_size": page_size,
        "avg_rating": avg,
    }


async def by_host(actor: Actor, host_id: str, unanswered_only: bool, page: int, page_size: int) -> dict[str, Any]:
    if host_id != actor.id:
        raise ApiError(403, "FORBIDDEN", "You can only list reviews of your own properties")
    items, total = await dal.by_host(host_id, unanswered_only, page, page_size)
    return {"items": await enrich(items, True, True), "total": total, "page": page, "page_size": page_size}


async def respond(actor: Actor, review_id: str, response_text: str) -> dict[str, Any]:
    review = await dal.get_by_id(review_id)
    if review is None:
        raise ApiError(404, "NOT_FOUND", "Review not found", {"review_id": review_id})
    if review["host_id"] != actor.id:
        raise ApiError(403, "FORBIDDEN", "Only the host of the property can respond to its reviews")
    text = response_text.strip()
    if not text:
        raise ApiError(400, "VALIDATION_ERROR", "response_text must not be blank", {"field": "response_text"})
    updated = await dal.set_response(review_id, actor.id, text)
    if updated is None:
        # already answered: the same text again is a retry (repair the event), anything else is a conflict
        if review.get("response_text") != text:
            raise ApiError(409, "DUPLICATE_REQUEST", "This review already has a response", {"review_id": review_id})
        updated = review
    out = to_api(updated)
    await _announce("responded", out, actor)
    return (await enrich([out], True, True))[0]
