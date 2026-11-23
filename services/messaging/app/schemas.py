"""Pydantic request/response models for messaging-service (main.md 8.4, 7.2)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class OpenThread(BaseModel):
    property_id: str
    other_user_id: str
    reservation_id: str | None = None


class ThreadRef(BaseModel):
    thread_id: str


class ByUser(BaseModel):
    user_id: str
    limit: int = Field(default=50, ge=1, le=100)


class ListMessages(BaseModel):
    thread_id: str
    before: datetime | None = None  # only messages strictly older than this timestamp
    limit: int = Field(default=50, ge=1, le=50)


class SendMessage(BaseModel):
    thread_id: str
    message_text: str = Field(min_length=1, max_length=2000)


class MarkRead(BaseModel):
    thread_id: str
    up_to_message_id: str


class Person(BaseModel):
    user_id: str
    role: Literal["guest", "host"]
    name: str


class Thread(BaseModel):
    thread_id: str
    property_id: str
    reservation_id: str | None = None
    participant_ids: list[str]
    pair_key: str
    created_datetime: datetime
    last_message_at: datetime | None = None
    last_message_preview: str | None = None
    # joined for the UI (read-only lookups in MySQL)
    property_title: str | None = None
    other: Person | None = None
    unread_count: int = 0


class ThreadList(BaseModel):
    items: list[Thread]


class Message(BaseModel):
    message_id: str
    thread_id: str
    sender_id: str
    receiver_id: str
    timestamp: datetime
    message_text: str
    delivery_status: Literal["SENT", "DELIVERED", "READ"]
    trace_id: str


class MessageList(BaseModel):
    items: list[Message]  # oldest first within the page
    has_more: bool


class Updated(BaseModel):
    updated: int
