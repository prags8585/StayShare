"""Pydantic request/response models for property-service (main.md 8.4)."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

PROPERTY_TYPES = ("APARTMENT", "HOUSE", "CONDO", "CABIN", "VILLA", "PRIVATE_ROOM")
AMENITIES = ("wifi", "kitchen", "parking", "washer", "dryer", "air_conditioning", "heating", "pool", "hot_tub",
             "gym", "pet_friendly", "workspace", "tv", "ev_charger", "self_check_in")
PropertyType = Literal["APARTMENT", "HOUSE", "CONDO", "CABIN", "VILLA", "PRIVATE_ROOM"]


def _amenities(v: list[str] | None) -> list[str] | None:
    if v is None:
        return v
    bad = sorted(set(v) - set(AMENITIES))
    if bad:
        raise ValueError(f"unknown amenities {bad}; allowed: {', '.join(AMENITIES)}")
    return sorted(set(v))


class PropertyFields(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    property_type: PropertyType
    address_line: str | None = Field(default=None, max_length=255)
    neighborhood: str | None = Field(default=None, max_length=120)
    city: str = Field(min_length=1, max_length=100)
    state: str | None = Field(default=None, max_length=64)
    country: str = Field(default="USA", max_length=64)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    capacity: int = Field(ge=1, le=50)
    bedrooms: int = Field(default=1, ge=0, le=50)
    bathrooms: float = Field(default=1.0, ge=0, le=50)
    nightly_price: float = Field(gt=0, le=100000)
    cleaning_fee: float = Field(default=0, ge=0, le=100000)
    amenities: list[str] = Field(default_factory=list)

    _amen = field_validator("amenities")(_amenities)


class PropertyCreate(PropertyFields):
    pass


class PropertyUpdate(BaseModel):
    """Every field optional. `version` is the optimistic-lock token the client last read."""

    property_id: str
    version: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    property_type: PropertyType | None = None
    address_line: str | None = Field(default=None, max_length=255)
    neighborhood: str | None = Field(default=None, max_length=120)
    city: str | None = Field(default=None, min_length=1, max_length=100)
    state: str | None = Field(default=None, max_length=64)
    country: str | None = Field(default=None, max_length=64)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    capacity: int | None = Field(default=None, ge=1, le=50)
    bedrooms: int | None = Field(default=None, ge=0, le=50)
    bathrooms: float | None = Field(default=None, ge=0, le=50)
    nightly_price: float | None = Field(default=None, gt=0, le=100000)
    cleaning_fee: float | None = Field(default=None, ge=0, le=100000)
    status: Literal["ACTIVE", "INACTIVE"] | None = None
    amenities: list[str] | None = None

    _amen = field_validator("amenities")(_amenities)


class PropertyId(BaseModel):
    property_id: str


class HostSummary(BaseModel):
    host_id: str
    name: str
    verification_status: str
    response_rate: float
    response_time_minutes: int
    host_since: date


class Property(BaseModel):
    property_id: str
    host_id: str
    title: str
    description: str | None = None
    property_type: PropertyType
    address_line: str | None = None
    neighborhood: str | None = None
    city: str
    state: str | None = None
    country: str
    latitude: float | None = None
    longitude: float | None = None
    capacity: int
    bedrooms: int
    bathrooms: float
    nightly_price: float
    cleaning_fee: float
    status: Literal["ACTIVE", "INACTIVE", "DELETED"]
    rating: float | None = None
    review_count: int
    version: int
    amenities: list[str]
    host: HostSummary | None = None
    created_datetime: str | None = None
    updated_datetime: str | None = None


class PropertySummary(BaseModel):
    property_id: str
    host_id: str
    title: str
    city: str
    neighborhood: str | None = None
    property_type: PropertyType
    capacity: int
    bedrooms: int
    nightly_price: float
    latitude: float | None = None
    longitude: float | None = None
    rating: float | None = None
    review_count: int
    amenities: list[str]
    status: str = "ACTIVE"
    # Present only for a flexible-date search.  The requested dates stay in the
    # request; these fields say which nearby window is actually available.
    available_check_in: date | None = None
    available_check_out: date | None = None
    date_shift_days: int | None = None


class SearchRequest(BaseModel):
    city: str | None = Field(default=None, max_length=100)
    check_in: date | None = None
    check_out: date | None = None
    flexible_days: int = Field(default=0, ge=0, le=3)
    guests: int | None = Field(default=None, ge=1, le=50)
    min_price: float | None = Field(default=None, ge=0)
    max_price: float | None = Field(default=None, ge=0)
    property_types: list[PropertyType] | None = None
    amenities: list[str] | None = None
    min_rating: float | None = Field(default=None, ge=0, le=5)
    host_id: str | None = None
    text: str | None = Field(default=None, max_length=100)
    sort: Literal["relevance", "price_asc", "price_desc", "rating"] = "relevance"
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=50)
    strategy: Literal["mysql", "mongo"] = "mysql"

    _amen = field_validator("amenities")(_amenities)

    @model_validator(mode="after")
    def _check(self) -> SearchRequest:
        if (self.check_in is None) != (self.check_out is None):
            raise ValueError("check_in and check_out must be given together")
        if self.check_in and self.check_out and self.check_out <= self.check_in:
            raise ValueError("check_out must be after check_in")
        if self.flexible_days and not (self.check_in and self.check_out):
            raise ValueError("flexible_days requires check_in and check_out")
        if self.min_price is not None and self.max_price is not None and self.min_price > self.max_price:
            raise ValueError("min_price must not exceed max_price")
        return self


class SearchResponse(BaseModel):
    items: list[PropertySummary]
    total: int
    page: int
    page_size: int


class SaveRequest(BaseModel):
    property_id: str
    saved: bool


class SavedRequest(BaseModel):
    guest_id: str
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=50)


class AvailabilityRequest(BaseModel):
    property_id: str
    action: Literal["get", "block", "unblock", "update"]
    start_date: date | None = None
    end_date: date | None = None
    availability_id: str | None = None
    version: int | None = Field(default=None, ge=1)
    note: str | None = Field(default=None, max_length=255)


class Block(BaseModel):
    availability_id: str
    property_id: str
    start_date: date
    end_date: date
    status: Literal["AVAILABLE", "BLOCKED"]
    source: str
    note: str | None = None
    version: int


class TakenRange(BaseModel):
    check_in: date
    check_out: date
    source: Literal["reservation", "block"]


class AvailabilityResponse(BaseModel):
    blocks: list[Block]
    taken_ranges: list[TakenRange]
    block: Block | None = None  # the block created/changed by block|update|unblock
