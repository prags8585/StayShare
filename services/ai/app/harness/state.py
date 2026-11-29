"""AI task state machine (main.md Phase 5 "Task states", PDF 7.5.1 "Workflow state").

QUEUED -> PLANNING -> PARSING -> ROUND_0 -> ROUND_1 -> ROUND_2 -> DECIDING -> EXPLAINING -> AWAITING_APPROVAL
       -> APPROVED | EDITED | REJECTED;   FAILED / TIMED_OUT from any non-final state.

Every move is a compare-and-set in Mongo (`find_one_and_update` with the expected current status), so the chair's
Kafka handler and its deadline loop (or two chair replicas) can never both advance the same task.
"""

from __future__ import annotations

from typing import Any

ORDER = ["QUEUED", "PLANNING", "PARSING", "ROUND_0", "ROUND_1", "ROUND_2", "DECIDING", "EXPLAINING",
         "AWAITING_APPROVAL"]
FINAL = {"APPROVED", "EDITED", "REJECTED", "FAILED", "TIMED_OUT"}
ERROR_EXITS = {"FAILED", "TIMED_OUT"}

ALLOWED: dict[str, set[str]] = {s: ({ORDER[i + 1]} if i + 1 < len(ORDER) else set()) | ERROR_EXITS
                                for i, s in enumerate(ORDER)}
ALLOWED["AWAITING_APPROVAL"] = {"APPROVED", "EDITED", "REJECTED"} | ERROR_EXITS
for _s in FINAL:
    ALLOWED[_s] = set()


class InvalidTransition(Exception):
    pass


def check(frm: str, to: str) -> None:
    if to not in ALLOWED.get(frm, set()):
        raise InvalidTransition(f"{frm} -> {to} is not allowed")


def is_before(status: str, other: str) -> bool:
    """True if `status` comes before `other` on the happy path (final/error states are never 'before')."""
    return status in ORDER and other in ORDER and ORDER.index(status) < ORDER.index(other)


async def transition(tasks_coll, task_id: str, frm: str | set[str], to: str,
                     extra: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Atomically move a task from `frm` to `to`. Returns the updated task, or None if someone else moved it."""
    from stayshare_common.timeutil import utcnow

    froms = {frm} if isinstance(frm, str) else set(frm)
    for f in froms:
        check(f, to)
    now = utcnow()
    update: dict[str, Any] = {"$set": {"status": to, "updated_at": now, **(extra or {})},
                              "$push": {"status_history": {"from": "|".join(sorted(froms)), "to": to, "at": now}}}
    doc = await tasks_coll.find_one_and_update({"task_id": task_id, "status": {"$in": sorted(froms)}}, update,
                                               return_document=True)
    return doc
