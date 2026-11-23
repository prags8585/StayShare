"""Pydantic request/response models for user-service (main.md 8.3, 8.4)."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^[0-9+()\-\s.]{7,32}$")


def _check_email(v: str) -> str:
    v = v.strip().lower()
    if not EMAIL_RE.match(v) or len(v) > 255:
        raise ValueError("must be a valid email address")
    return v


def _check_phone(v: str | None) -> str | None:
    if v is not None and not PHONE_RE.match(v):
        raise ValueError("must be a valid phone number")
    return v


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=200)
    role: Literal["guest", "host"]


class LoginResponse(BaseModel):
    access_token: str
    actor_id: str
    role: Literal["guest", "host"]
    expires_in: int


# ----------------------------------------------------------------------------- guests
class GuestCreate(BaseModel):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    email: str
    password: str = Field(min_length=8, max_length=200)
    phone: str | None = None
    location: str | None = Field(default=None, max_length=255)
    profile_photo_url: str | None = Field(default=None, max_length=512)
    preferences: dict[str, Any] | None = None

    _email = field_validator("email")(_check_email)
    _phone = field_validator("phone")(_check_phone)


class GuestGet(BaseModel):
    guest_id: str


class GuestUpdate(BaseModel):
    guest_id: str
    first_name: str | None = Field(default=None, min_length=1, max_length=80)
    last_name: str | None = Field(default=None, min_length=1, max_length=80)
    phone: str | None = None
    location: str | None = Field(default=None, max_length=255)
    profile_photo_url: str | None = Field(default=None, max_length=512)
    preferences: dict[str, Any] | None = None

    _phone = field_validator("phone")(_check_phone)


class GuestSearch(BaseModel):
    query: str | None = Field(default=None, max_length=100)
    location: str | None = Field(default=None, max_length=100)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=50)


class Guest(BaseModel):
    guest_id: str
    first_name: str
    last_name: str
    email: str
    phone: str | None = None
    location: str | None = None
    profile_photo_url: str | None = None
    preferences: dict[str, Any] | None = None
    saved_properties_count: int = 0
    booking_count: int = 0
    profile_created_datetime: datetime
    updated_datetime: datetime


class GuestList(BaseModel):
    items: list[Guest]
    total: int
    page: int
    page_size: int


# ----------------------------------------------------------------------------- hosts
class HostCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    email: str
    password: str = Field(min_length=8, max_length=200)
    phone: str | None = None
    profile_photo_url: str | None = Field(default=None, max_length=512)

    _email = field_validator("email")(_check_email)
    _phone = field_validator("phone")(_check_phone)


class HostGet(BaseModel):
    host_id: str


class HostUpdate(BaseModel):
    host_id: str
    name: str | None = Field(default=None, min_length=1, max_length=160)
    phone: str | None = None
    profile_photo_url: str | None = Field(default=None, max_length=512)

    _phone = field_validator("phone")(_check_phone)


class Host(BaseModel):
    host_id: str
    name: str
    email: str
    phone: str | None = None
    profile_photo_url: str | None = None
    verification_status: Literal["UNVERIFIED", "PENDING", "VERIFIED"]
    response_rate: float
    response_time_minutes: int
    host_since: date
    access_level: Literal["STANDARD", "SUPERHOST", "ADMIN"]
    updated_datetime: datetime


class Deleted(BaseModel):
    deleted: bool = True
