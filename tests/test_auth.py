from helpdesk.service import hash_key


def test_health_needs_no_key(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_missing_key_is_rejected(client):
    assert client.get("/tickets").status_code == 401


def test_wrong_key_is_rejected(client, agent):
    response = client.get("/tickets", headers={"X-API-Key": "hd_wrong"})
    assert response.status_code == 401


def test_only_the_hash_is_stored(session, agent):
    assert agent.user.api_key_hash == hash_key(agent.key)
    assert agent.key not in agent.user.api_key_hash


def test_reporter_cannot_see_someone_elses_ticket(new_ticket, other_reporter, agent):
    key = new_ticket()["key"]
    assert other_reporter.get(f"/tickets/{key}").status_code == 404
    assert agent.get(f"/tickets/{key}").status_code == 200


def test_reporter_list_only_shows_own_tickets(new_ticket, reporter, other_reporter):
    new_ticket()
    other_reporter.post(
        "/tickets",
        json={"title": "Printer jam", "description": "Floor 3", "category": "hardware"},
    )
    assert reporter.get("/tickets").json()["total"] == 1
    assert other_reporter.get("/tickets").json()["total"] == 1


def test_reporter_cannot_change_status_or_assign(new_ticket, reporter, agent):
    key = new_ticket()["key"]
    r1 = reporter.post(f"/tickets/{key}/status", json={"status": "in_progress"})
    r2 = reporter.post(f"/tickets/{key}/assign", json={"assignee_id": agent.user.id})
    assert r1.status_code == r2.status_code == 403


def test_stats_are_for_agents_only(reporter):
    assert reporter.get("/stats").status_code == 403
