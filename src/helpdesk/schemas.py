"""Request and response bodies."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from .models import Category, Priority, Role, Status

# SQLite drops the timezone; all stored times are UTC, so say so in the output.
UTCDateTime = Annotated[
    datetime, AfterValidator(lambda v: v if v.tzinfo else v.replace(tzinfo=UTC))
]


class TicketCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=1, max_length=10_000)
    category: Category
    priority: Priority = Priority.medium

    @field_validator("title", "description")
    @classmethod
    def strip_and_require(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


class StatusChange(BaseModel):
    status: Status
    note: str | None = Field(default=None, max_length=2_000)


class Assign(BaseModel):
    assignee_id: int | None


class CommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=10_000)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    role: Role


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    body: str
    author: UserOut
    created_at: UTCDateTime


class TicketOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    title: str
    description: str
    category: Category
    priority: Priority
    status: Status
    reporter: UserOut
    assignee: UserOut | None
    created_at: UTCDateTime
    updated_at: UTCDateTime
    due_at: UTCDateTime
    resolved_at: UTCDateTime | None
    overdue: bool = False


class TicketDetail(TicketOut):
    events: list[EventOut]


class TicketPage(BaseModel):
    items: list[TicketOut]
    total: int
    limit: int
    offset: int


class Stats(BaseModel):
    open_by_priority: dict[Priority, int]
    overdue: int
    resolved_last_7_days: int
    median_resolution_hours: float | None
