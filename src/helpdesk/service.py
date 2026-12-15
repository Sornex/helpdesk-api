"""Business rules, kept apart from HTTP so they can be tested directly."""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import (
    SLA,
    TRANSITIONS,
    UNRESOLVED,
    Event,
    Priority,
    Role,
    Status,
    Ticket,
    User,
    utcnow,
)


class NotFound(Exception):
    pass


class Forbidden(Exception):
    pass


class Conflict(Exception):
    pass


def hash_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode()).hexdigest()


def create_user(session: Session, name: str, role: Role) -> tuple[User, str]:
    """Create a user and return it with its API key. The key is shown only once."""
    api_key = "hd_" + secrets.token_urlsafe(24)
    user = User(name=name, role=role, api_key_hash=hash_key(api_key))
    session.add(user)
    session.commit()
    return user, api_key


def user_for_key(session: Session, api_key: str) -> User | None:
    return session.scalar(select(User).where(User.api_key_hash == hash_key(api_key)))


def as_utc(value: datetime) -> datetime:
    # SQLite returns naive datetimes; everything here is stored in UTC.
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def is_overdue(ticket: Ticket, now: datetime | None = None) -> bool:
    now = now or utcnow()
    if ticket.status not in UNRESOLVED or ticket.status == Status.waiting:
        return False
    return as_utc(ticket.due_at) < now


def parse_key(key: str) -> int:
    prefix, _, number = key.upper().partition("-")
    if prefix != "TCK" or not number.isdigit():
        raise NotFound(key)
    return int(number)


def get_ticket(session: Session, key: str, user: User) -> Ticket:
    ticket = session.get(Ticket, parse_key(key))
    if ticket is None:
        raise NotFound(key)
    if user.role == Role.reporter and ticket.reporter_id != user.id:
        # Reporters only see their own tickets; answer 404 so IDs do not leak.
        raise NotFound(key)
    return ticket


def create_ticket(session: Session, user: User, data) -> Ticket:
    now = utcnow()
    ticket = Ticket(
        title=data.title,
        description=data.description,
        category=data.category,
        priority=data.priority,
        status=Status.open,
        reporter_id=user.id,
        created_at=now,
        updated_at=now,
        due_at=now + SLA[data.priority],
    )
    session.add(ticket)
    session.commit()
    return ticket


def list_tickets(
    session: Session,
    user: User,
    *,
    status: Status | None = None,
    priority: Priority | None = None,
    assignee_id: int | None = None,
    overdue: bool | None = None,
    q: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[Ticket], int]:
    stmt = select(Ticket)
    if user.role == Role.reporter:
        stmt = stmt.where(Ticket.reporter_id == user.id)
    if status:
        stmt = stmt.where(Ticket.status == status)
    if priority:
        stmt = stmt.where(Ticket.priority == priority)
    if assignee_id is not None:
        stmt = stmt.where(Ticket.assignee_id == assignee_id)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(
            func.lower(Ticket.title).like(like) | func.lower(Ticket.description).like(like)
        )
    if overdue:
        stmt = stmt.where(
            Ticket.status.in_([Status.open, Status.in_progress]), Ticket.due_at < utcnow()
        )

    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    # Most urgent first: earliest deadline among unresolved tickets.
    rows = session.scalars(stmt.order_by(Ticket.due_at, Ticket.id).limit(limit).offset(offset))
    return list(rows), total


def change_status(session: Session, ticket: Ticket, user: User, new: Status, note: str | None):
    if user.role != Role.agent:
        raise Forbidden("only agents can change the status")
    old = ticket.status
    if new not in TRANSITIONS[old]:
        raise Conflict(f"cannot move a ticket from {old.value} to {new.value}")

    now = utcnow()
    if old == Status.waiting:
        # The SLA clock pauses while we wait for the reporter.
        waited = now - as_utc(_last_status_change(ticket) or ticket.created_at)
        ticket.due_at = as_utc(ticket.due_at) + waited
    if new == Status.resolved:
        ticket.resolved_at = now
    elif old == Status.resolved and new == Status.in_progress:
        ticket.resolved_at = None  # reopened

    ticket.status = new
    ticket.updated_at = now
    body = f"{old.value} -> {new.value}" + (f": {note}" if note else "")
    ticket.events.append(Event(author_id=user.id, kind="status", body=body, created_at=now))
    session.commit()
    return ticket


def _last_status_change(ticket: Ticket) -> datetime | None:
    for event in reversed(ticket.events):
        if event.kind == "status":
            return event.created_at
    return None


def assign(session: Session, ticket: Ticket, user: User, assignee_id: int | None) -> Ticket:
    if user.role != Role.agent:
        raise Forbidden("only agents can assign tickets")
    if assignee_id is not None:
        assignee = session.get(User, assignee_id)
        if assignee is None or assignee.role != Role.agent:
            raise Conflict("tickets can only be assigned to agents")
        body = f"assigned to {assignee.name}"
    else:
        body = "unassigned"
    ticket.assignee_id = assignee_id
    ticket.updated_at = utcnow()
    ticket.events.append(Event(author_id=user.id, kind="assign", body=body))
    session.commit()
    return ticket


def add_comment(session: Session, ticket: Ticket, user: User, body: str) -> Ticket:
    if ticket.status == Status.closed:
        raise Conflict("closed tickets cannot be commented on")
    ticket.events.append(Event(author_id=user.id, kind="comment", body=body.strip()))
    ticket.updated_at = utcnow()
    session.commit()
    return ticket


def stats(session: Session, now: datetime | None = None) -> dict:
    now = now or utcnow()
    open_rows = session.execute(
        select(Ticket.priority, func.count())
        .where(Ticket.status.in_(UNRESOLVED))
        .group_by(Ticket.priority)
    ).all()
    open_by_priority = {p: 0 for p in Priority}
    open_by_priority.update({p: n for p, n in open_rows})

    unresolved = session.scalars(select(Ticket).where(Ticket.status.in_(UNRESOLVED)))
    overdue = sum(1 for t in unresolved if is_overdue(t, now))

    since = now - timedelta(days=7)
    resolved = session.scalars(select(Ticket).where(Ticket.resolved_at.is_not(None))).all()
    recent = [t for t in resolved if as_utc(t.resolved_at) >= since]
    hours = [
        (as_utc(t.resolved_at) - as_utc(t.created_at)).total_seconds() / 3600 for t in resolved
    ]
    return {
        "open_by_priority": open_by_priority,
        "overdue": overdue,
        "resolved_last_7_days": len(recent),
        "median_resolution_hours": round(median(hours), 2) if hours else None,
    }
