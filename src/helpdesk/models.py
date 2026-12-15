"""Database tables and the ticket workflow rules."""

from __future__ import annotations

import enum
from datetime import UTC, datetime, timedelta

from sqlalchemy import DateTime, Enum, ForeignKey, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Category(enum.StrEnum):
    network = "network"
    accounts = "accounts"
    email = "email"
    hardware = "hardware"
    services = "services"
    software = "software"
    other = "other"


class Priority(enum.StrEnum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class Status(enum.StrEnum):
    open = "open"
    in_progress = "in_progress"
    waiting = "waiting"
    resolved = "resolved"
    closed = "closed"


class Role(enum.StrEnum):
    reporter = "reporter"
    agent = "agent"


# How long a ticket may stay unresolved before it breaches its SLA.
SLA = {
    Priority.critical: timedelta(hours=4),
    Priority.high: timedelta(hours=8),
    Priority.medium: timedelta(days=2),
    Priority.low: timedelta(days=5),
}

# Allowed status changes. Anything not listed is rejected with 409.
TRANSITIONS: dict[Status, set[Status]] = {
    Status.open: {Status.in_progress, Status.resolved, Status.closed},
    Status.in_progress: {Status.waiting, Status.resolved},
    Status.waiting: {Status.in_progress, Status.resolved},
    Status.resolved: {Status.closed, Status.in_progress},  # reopen
    Status.closed: set(),
}

UNRESOLVED = (Status.open, Status.in_progress, Status.waiting)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    role: Mapped[Role] = mapped_column(Enum(Role))
    # Only a SHA-256 hash of the API key is stored, never the key itself.
    api_key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)


class Ticket(Base):
    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[Category] = mapped_column(Enum(Category))
    priority: Mapped[Priority] = mapped_column(Enum(Priority), index=True)
    status: Mapped[Status] = mapped_column(Enum(Status), default=Status.open, index=True)
    reporter_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    reporter: Mapped[User] = relationship(foreign_keys=[reporter_id])
    assignee: Mapped[User | None] = relationship(foreign_keys=[assignee_id])
    events: Mapped[list[Event]] = relationship(
        back_populates="ticket", order_by="Event.id", cascade="all, delete-orphan"
    )

    @property
    def key(self) -> str:
        return f"TCK-{self.id:04d}"


class Event(Base):
    """Append-only history: comments and every status or assignee change."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(20))  # "comment" | "status" | "assign"
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    ticket: Mapped[Ticket] = relationship(back_populates="events")
    author: Mapped[User] = relationship()
