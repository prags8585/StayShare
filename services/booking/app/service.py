"""Business logic for booking-service: the reservation state machine (main.md 7.1), pricing, request rules.

Pure functions only here, so every transition is unit-testable without a database.

    (request) --worker--> PENDING --host approve--> CONFIRMED --check_out passed--> COMPLETED
         |                  |  |--host decline--> DECLINED
         |                  |  |--guest/host cancel--> CANCELLED
         |                  |  `--hold_expires_at passed--> EXPIRED
         `--worker conflict--> REJECTED            CONFIRMED --guest/host cancel--> CANCELLED
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

# action -> {from_status: to_status}
TRANSITIONS: dict[str, dict[str, str]] = {
    "approve": {"PENDING": "CONFIRMED"},
    "decline": {"PENDING": "DECLINED"},
    "cancel": {"PENDING": "CANCELLED", "CONFIRMED": "CANCELLED"},
    "expire": {"PENDING": "EXPIRED"},
    "complete": {"CONFIRMED": "COMPLETED"},
}
# action -> topic (complete has no topic in main.md 6.3: it is only recorded in the history table)
TOPIC_FOR_STATUS = {"CONFIRMED": "booking.approved", "DECLINED": "booking.declined",
                    "CANCELLED": "booking.cancelled", "EXPIRED": "booking.expired"}
# who may trigger an action: "host" = the host of the reservation, "guest" = its guest, "system" = a job
ACTORS: dict[str, tuple[str, ...]] = {"approve": ("host",), "decline": ("host",), "cancel": ("guest", "host"),
                                      "expire": ("system",), "complete": ("system",)}
TAKEN_STATUSES = ("PENDING", "CONFIRMED")  # these hold dates (main.md 7.1)

NAMESPACE = uuid.UUID("5a3f6a40-9d1e-4a52-9a53-7b1c2f0e6a11")


class InvalidTransition(Exception):
    def __init__(self, action: str, current: str, message: str | None = None):
        self.action, self.current = action, current
        super().__init__(message or f"Cannot {action} a reservation that is {current}")


def next_status(action: str, current: str) -> str:
    """The status after `action`, or InvalidTransition."""
    try:
        return TRANSITIONS[action][current]
    except KeyError:
        raise InvalidTransition(action, current) from None


def reservation_id_for(idempotency_key: str) -> str:
    """Deterministic id: the same Idempotency-Key always maps to the same reservation, so a retry or a duplicate
    event can never describe two different reservations."""
    return str(uuid.uuid5(NAMESPACE, idempotency_key))


def _money(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def price_breakdown(check_in: date, check_out: date, nightly_price: Any, cleaning_fee: Any) -> dict[str, float | int]:
    """main.md 8.4: subtotal = nights x nightly; service_fee = round(0.10 x subtotal, 2); total adds cleaning."""
    nights = (check_out - check_in).days
    nightly, cleaning = _money(Decimal(str(nightly_price))), _money(Decimal(str(cleaning_fee)))
    subtotal = _money(nightly * nights)
    service_fee = _money(subtotal * Decimal("0.10"))
    total = subtotal + cleaning + service_fee
    return {"nights": nights, "nightly_price": float(nightly), "subtotal": float(subtotal),
            "cleaning_fee": float(cleaning), "service_fee": float(service_fee), "total": float(total)}


def reject_reason(*, today: date, check_in: date, check_out: date, guest_count: int, capacity: int | None,
                  property_status: str | None, overlaps: bool) -> tuple[str, str] | None:
    """(reason_code, message) when a request must be REJECTED, else None. Order matters and is documented in
    docs/api/bookings.md: availability of the property, then validity, then capacity, then dates."""
    if property_status != "ACTIVE" or capacity is None:
        return "PROPERTY_UNAVAILABLE", "The property is not available for booking"
    if check_out <= check_in or check_in < today:
        return "VALIDATION_ERROR", "Check-in must be today or later and check-out after check-in"
    if guest_count > capacity:
        return "CAPACITY_EXCEEDED", f"The property sleeps {capacity} guests, {guest_count} requested"
    if overlaps:
        return "DATE_CONFLICT", f"Dates {check_in}..{check_out} are no longer available"
    return None
