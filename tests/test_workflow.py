from datetime import datetime, timedelta

import pytest

from helpdesk.models import Ticket


def move(agent, key, status, note=None):
    return agent.post(f"/tickets/{key}/status", json={"status": status, "note": note})


def test_happy_path(new_ticket, agent):
    key = new_ticket()["key"]
    for status in ("in_progress", "resolved", "closed"):
        r = move(agent, key, status)
        assert r.status_code == 200, r.text
    t = r.json()
    assert t["status"] == "closed"
    assert t["resolved_at"] is not None
    assert [e["body"] for e in t["events"]] == [
        "open -> in_progress",
        "in_progress -> resolved",
        "resolved -> closed",
    ]


@pytest.mark.parametrize(
    "path,illegal",
    [
        ([], "waiting"),  # must be in progress first
        (["in_progress", "resolved", "closed"], "in_progress"),  # closed is final
        (["in_progress"], "open"),  # no way back to open
        (["in_progress"], "closed"),  # resolve before closing
    ],
)
def test_illegal_transitions_are_409(new_ticket, agent, path, illegal):
    key = new_ticket()["key"]
    for status in path:
        assert move(agent, key, status).status_code == 200
    r = move(agent, key, illegal)
    assert r.status_code == 409
    assert "cannot move" in r.json()["detail"]


def test_reopen_clears_resolved_at(new_ticket, agent):
    key = new_ticket()["key"]
    move(agent, key, "in_progress")
    move(agent, key, "resolved")
    t = move(agent, key, "in_progress", note="still broken").json()
    assert t["resolved_at"] is None
    assert t["events"][-1]["body"] == "resolved -> in_progress: still broken"


def test_closed_ticket_rejects_comments(new_ticket, agent, reporter):
    key = new_ticket()["key"]
    move(agent, key, "closed")
    assert reporter.post(f"/tickets/{key}/comments", json={"body": "hello?"}).status_code == 409


def test_assign_and_unassign(new_ticket, agent, agent2):
    key = new_ticket()["key"]
    t = agent.post(f"/tickets/{key}/assign", json={"assignee_id": agent2.user.id}).json()
    assert t["assignee"]["name"] == "Ben Agent"
    assert agent.get("/tickets", params={"assignee_id": agent2.user.id}).json()["total"] == 1
    t = agent.post(f"/tickets/{key}/assign", json={"assignee_id": None}).json()
    assert t["assignee"] is None
    assert [e["body"] for e in t["events"]] == ["assigned to Ben Agent", "unassigned"]


def test_cannot_assign_to_reporter_or_unknown(new_ticket, agent, reporter):
    key = new_ticket()["key"]
    for target in (reporter.user.id, 999):
        r = agent.post(f"/tickets/{key}/assign", json={"assignee_id": target})
        assert r.status_code == 409


def _age(session, key, **delta):
    """Move a ticket into the past by shifting its timestamps."""
    ticket = session.get(Ticket, int(key.split("-")[1]))
    shift = timedelta(**delta)
    ticket.created_at -= shift
    ticket.due_at -= shift
    for event in ticket.events:
        event.created_at -= shift
    session.commit()
    session.expire_all()


def test_overdue_flag_and_filter(new_ticket, agent, session):
    late = new_ticket(title="late", priority="critical")["key"]
    new_ticket(title="fine", priority="low")
    _age(session, late, hours=5)

    assert agent.get(f"/tickets/{late}").json()["overdue"] is True
    overdue = agent.get("/tickets", params={"overdue": True}).json()
    assert [t["title"] for t in overdue["items"]] == ["late"]


def test_waiting_pauses_the_sla_clock(new_ticket, agent, session):
    key = new_ticket(priority="critical")["key"]
    move(agent, key, "in_progress")
    move(agent, key, "waiting")
    before = agent.get(f"/tickets/{key}").json()["due_at"]

    _age(session, key, hours=10)  # we waited 10h for the reporter
    t = agent.get(f"/tickets/{key}").json()
    assert t["overdue"] is False  # waiting tickets never count as overdue

    t = move(agent, key, "in_progress").json()
    original_due = datetime.fromisoformat(before) - timedelta(hours=10)
    gained = datetime.fromisoformat(t["due_at"]) - original_due
    assert timedelta(hours=9, minutes=59) < gained < timedelta(hours=10, minutes=1)
    assert t["overdue"] is False


def test_resolved_ticket_is_never_overdue(new_ticket, agent, session):
    key = new_ticket(priority="critical")["key"]
    move(agent, key, "resolved")
    _age(session, key, days=1)
    assert agent.get(f"/tickets/{key}").json()["overdue"] is False


def test_stats(new_ticket, agent, session):
    a = new_ticket(priority="critical")["key"]
    new_ticket(priority="low")
    b = new_ticket(priority="high")["key"]
    _age(session, a, hours=6)
    move(agent, b, "in_progress")
    move(agent, b, "resolved")

    s = agent.get("/stats").json()
    assert s["open_by_priority"] == {"low": 1, "medium": 0, "high": 0, "critical": 1}
    assert s["overdue"] == 1
    assert s["resolved_last_7_days"] == 1
    assert s["median_resolution_hours"] is not None
    assert 0 <= s["median_resolution_hours"] < 0.1


def test_stats_empty(agent):
    s = agent.get("/stats").json()
    assert s["overdue"] == 0
    assert s["median_resolution_hours"] is None
