from datetime import datetime, timedelta

import pytest


def parse(ts: str) -> datetime:
    value = datetime.fromisoformat(ts)
    assert value.tzinfo is not None  # API always returns aware UTC timestamps
    return value


def test_create_ticket_sets_defaults(new_ticket):
    t = new_ticket()
    assert t["key"] == "TCK-0001"
    assert t["status"] == "open"
    assert t["assignee"] is None
    assert t["reporter"]["name"] == "Rita Reporter"
    assert t["events"] == []
    assert t["overdue"] is False


def test_keys_are_sequential(new_ticket):
    assert [new_ticket()["key"] for _ in range(3)] == ["TCK-0001", "TCK-0002", "TCK-0003"]


@pytest.mark.parametrize(
    "priority,hours", [("critical", 4), ("high", 8), ("medium", 48), ("low", 120)]
)
def test_due_date_follows_sla(new_ticket, priority, hours):
    t = new_ticket(priority=priority)
    delta = parse(t["due_at"]) - parse(t["created_at"])
    assert delta == timedelta(hours=hours)


def test_priority_defaults_to_medium(reporter):
    body = {"title": "New mouse", "description": "Wheel broken", "category": "hardware"}
    r = reporter.post("/tickets", json=body)
    assert r.json()["priority"] == "medium"


@pytest.mark.parametrize(
    "body",
    [
        {"title": "  ", "description": "x", "category": "network"},
        {"title": "VPN", "description": "   ", "category": "network"},
        {"title": "VPN down", "description": "x", "category": "weather"},
        {"title": "VPN down", "description": "x", "category": "network", "priority": "urgent"},
        {"description": "x", "category": "network"},
    ],
)
def test_invalid_input_is_rejected(reporter, body):
    assert reporter.post("/tickets", json=body).status_code == 422


def test_title_is_stripped(new_ticket):
    assert new_ticket(title="  Laptop slow  ")["title"] == "Laptop slow"


@pytest.mark.parametrize("key", ["TCK-9999", "ABC-0001", "TCK-x", "1"])
def test_unknown_ticket_is_404(agent, key):
    assert agent.get(f"/tickets/{key}").status_code == 404


def test_key_lookup_is_case_insensitive(new_ticket, agent):
    new_ticket()
    assert agent.get("/tickets/tck-0001").status_code == 200


def test_filter_and_search(new_ticket, agent):
    new_ticket(title="VPN down", description="No connection at all", priority="critical")
    new_ticket(title="Outlook crashes", description="On start", category="email", priority="low")
    new_ticket(title="Slow network", description="VPN is very slow", priority="low")

    assert agent.get("/tickets", params={"priority": "low"}).json()["total"] == 2
    assert agent.get("/tickets", params={"q": "vpn"}).json()["total"] == 2
    assert agent.get("/tickets", params={"q": "OUTLOOK"}).json()["total"] == 1
    assert agent.get("/tickets", params={"status": "resolved"}).json()["total"] == 0


def test_list_is_sorted_by_deadline(new_ticket, agent):
    new_ticket(title="low one", priority="low")
    new_ticket(title="critical one", priority="critical")
    new_ticket(title="medium one", priority="medium")
    titles = [t["title"] for t in agent.get("/tickets").json()["items"]]
    assert titles == ["critical one", "medium one", "low one"]


def test_pagination(new_ticket, agent):
    for i in range(5):
        new_ticket(title=f"ticket {i}")
    page = agent.get("/tickets", params={"limit": 2, "offset": 4}).json()
    assert page["total"] == 5
    assert len(page["items"]) == 1
    assert agent.get("/tickets", params={"limit": 0}).status_code == 422
    assert agent.get("/tickets", params={"limit": 101}).status_code == 422


def test_comments_from_both_sides(new_ticket, reporter, agent):
    key = new_ticket()["key"]
    agent.post(f"/tickets/{key}/comments", json={"body": "Did you restart the client?"})
    r = reporter.post(f"/tickets/{key}/comments", json={"body": "Yes, no change."})
    assert r.status_code == 201
    events = r.json()["events"]
    assert [(e["kind"], e["author"]["name"]) for e in events] == [
        ("comment", "Anna Agent"),
        ("comment", "Rita Reporter"),
    ]


def test_empty_comment_rejected(new_ticket, reporter):
    key = new_ticket()["key"]
    assert reporter.post(f"/tickets/{key}/comments", json={"body": ""}).status_code == 422
