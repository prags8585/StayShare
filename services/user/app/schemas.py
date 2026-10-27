"""Pydantic request/response models for user-service."""

from typing import Literal

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=200)
    role: Literal["guest", "host"]


class LoginResponse(BaseModel):
    access_token: str
    actor_id: str
    role: Literal["guest", "host"]
    expires_in: int
