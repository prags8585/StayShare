"""Unit tests for every reservation state transition, valid and invalid (Phase 3 DoD). No database needed."""

from datetime import date

import pytest

from app import service

STATUSES = ["PENDING", "CONFIRMED", "DECLINED", "CANCELLED", "REJECTED", "EXPIRED", "COMPLETED"]

VALID = {
    ("approve", "PENDING"): "CONFIRMED",
    ("decline", "PENDING"): "DECLINED",
    ("cancel", "PENDING"): "CANCELLED",
    ("cancel", "CONFIRMED"): "CANCELLED",
    ("expire", "PENDING"): "EXPIRED",
    ("complete", "CONFIRMED"): "COMPLETED",
}


@pytest.mark.parametrize("action,frm,to", [(a, f, t) for (a, f), t in VALID.items()])
def test_valid_transitions(action, frm, to):
    assert service.next_status(action, frm) == to


ALL = [(a, s) for a in service.TRANSITIONS for s in STATUSES]


@pytest.mark.parametrize("action,status", [x for x in ALL if x not in VALID])
def test_every_other_move_is_invalid(action, status):
    with pytest.raises(service.InvalidTransition) as e:
        service.next_status(action, status)
    assert e.value.current == status and e.value.action == action


def test_terminal_states_allow_nothing():
    for terminal in ("DECLINED", "CANCELLED", "REJECTED", "EXPIRED", "COMPLETED"):
        for action in service.TRANSITIONS:
            with pytest.raises(service.InvalidTransition):
                service.next_status(action, terminal)


def test_unknown_action_is_invalid():
    with pytest.raises(service.InvalidTransition):
        service.next_status("teleport", "PENDING")


def test_who_may_do_what():
    assert service.ACTORS["approve"] == ("host",) and service.ACTORS["decline"] == ("host",)
    assert set(service.ACTORS["cancel"]) == {"guest", "host"}
    assert service.ACTORS["expire"] == ("system",)


def test_every_published_status_has_a_topic():
    assert set(service.TOPIC_FOR_STATUS) == {"CONFIRMED", "DECLINED", "CANCELLED", "EXPIRED"}  # not COMPLETED


def test_price_breakdown_follows_main_md():
    pb = service.price_breakdown(date(2026, 12, 1), date(2026, 12, 4), 100, 25)
    assert pb == {"nights": 3, "nightly_price": 100.0, "subtotal": 300.0, "cleaning_fee": 25.0,
                  "service_fee": 30.0, "total": 355.0}
    pb = service.price_breakdown(date(2026, 12, 1), date(2026, 12, 3), "107.82", "25.00")  # rounds half up to cents
    assert pb["subtotal"] == 215.64 and pb["service_fee"] == 21.56 and pb["total"] == 262.2


def test_reservation_id_is_deterministic_per_idempotency_key():
    assert service.reservation_id_for("k1") == service.reservation_id_for("k1")
    assert service.reservation_id_for("k1") != service.reservation_id_for("k2")


TODAY = date(2026, 11, 17)


def reject(**over):
    base = dict(today=TODAY, check_in=date(2026, 12, 1), check_out=date(2026, 12, 3), guest_count=2, capacity=4,
                property_status="ACTIVE", overlaps=False)
    return service.reject_reason(**{**base, **over})


def test_reject_reasons_and_their_order():
    assert reject() is None
    assert reject(overlaps=True)[0] == "DATE_CONFLICT"
    assert reject(guest_count=5)[0] == "CAPACITY_EXCEEDED"
    assert reject(property_status="INACTIVE")[0] == "PROPERTY_UNAVAILABLE"
    assert reject(property_status=None, capacity=None)[0] == "PROPERTY_UNAVAILABLE"
    assert reject(check_in=date(2026, 11, 1), check_out=date(2026, 11, 3))[0] == "VALIDATION_ERROR"  # in the past
    assert reject(check_out=date(2026, 12, 1))[0] == "VALIDATION_ERROR"  # zero nights
    assert reject(check_in=TODAY, check_out=date(2026, 11, 18)) is None  # today is allowed
    # when several reasons apply, the most fundamental wins
    assert reject(property_status="DELETED", guest_count=9, overlaps=True)[0] == "PROPERTY_UNAVAILABLE"
    assert reject(guest_count=9, overlaps=True)[0] == "CAPACITY_EXCEEDED"
