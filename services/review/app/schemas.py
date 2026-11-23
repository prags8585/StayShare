"""Pydantic request/response models for review-service (main.md 8.4, 7.2)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class CreateReview(BaseModel):
    reservation_id: str
    rating: int = Field(ge=1, le=5)
    review_text: str = Field(min_length=1, max_length=2000)


class ReviewRef(BaseModel):
    review_id: str


class ByReservation(BaseModel):
    reservation_id: str


class ByProperty(BaseModel):
    property_id: str
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=10, ge=1, le=50)


class ByHost(BaseModel):
    host_id: str
    unanswered_only: bool = False
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=50)


class Respond(BaseModel):
    review_id: str
    response_text: str = Field(min_length=1, max_length=2000)


class Review(BaseModel):
    review_id: str
    reservation_id: str
    property_id: str
    guest_id: str
    host_id: str
    rating: int
    review_text: str
    created_datetime: datetime
    response_text: str | None = None
    response_datetime: datetime | None = None
    trace_id: str | None = None
    # joined for the UI (read-only lookups in MySQL)
    guest_name: str | None = None
    property_title: str | None = None


class ReviewList(BaseModel):
    items: list[Review]
    total: int
    page: int
    page_size: int
    avg_rating: float | None = None
