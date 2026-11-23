"""Pydantic request/response models for booking-service (main.md 8.4)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

Status = Literal["PENDING", "CONFIRMED", "DECLINED", "CANCELLED", "REJECTED", "EXPIRED", "COMPLETED"]


class BookingRequest(BaseModel):
    property_id: str
    check_in: date
    check_out: date
    guest_count: int = Field(ge=1, le=50)
    guest_message: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _dates(self) -> BookingRequest:
        if self.check_out <= self.check_in:
            raise ValueError("check_out must be after check_in")
        return self


class ReservationRef(BaseModel):
    reservation_id: str


class DeclineRequest(ReservationRef):
    reason: str | None = Field(default=None, max_length=255)


class CancelRequest(ReservationRef):
    reason: str = Field(min_length=1, max_length=255)


class ByProperty(BaseModel):
    property_id: str
    status: Status | None = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=50)


class ByGuest(BaseModel):
    guest_id: str
    status: Status | None = None
    when: Literal["upcoming", "past", "all"] = "all"
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=50)


class Reservation(BaseModel):
    reservation_id: str
    property_id: str
    guest_id: str
    host_id: str
    check_in: date
    check_out: date
    guest_count: int
    nightly_price: float
    cleaning_fee: float
    total_price: float
    price_breakdown: dict[str, Any]
    booking_datetime: datetime
    status: Status
    hold_expires_at: datetime | None = None
    cancellation_reason: str | None = None
    guest_message: str | None = None
    trace_id: str
    version: int
    # convenience fields joined in for the UI (not part of the table)
    property_title: str | None = None
    property_city: str | None = None
    guest_name: str | None = None


class Processing(BaseModel):
    reservation_id: str
    status: Literal["PROCESSING"] = "PROCESSING"


class ReservationList(BaseModel):
    items: list[Reservation]
    total: int
    page: int
    page_size: int


class Accepted(BaseModel):
    reservation_id: str
    status: Literal["PROCESSING"] = "PROCESSING"
    trace_id: str | None = None
