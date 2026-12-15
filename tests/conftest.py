from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from helpdesk.app import create_app
from helpdesk.models import Role
from helpdesk.service import create_user


class Actor:
    """A test client bound to one user's API key."""

    def __init__(self, client: TestClient, user, key: str):
        self.client, self.user, self.key = client, user, key

    def _h(self):
        return {"X-API-Key": self.key}

    def get(self, url, **kw):
        return self.client.get(url, headers=self._h(), **kw)

    def post(self, url, **kw):
        return self.client.post(url, headers=self._h(), **kw)


@pytest.fixture
def app():
    app = create_app("sqlite://")
    yield app
    app.state.db.engine.dispose()


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def session(app):
    gen = app.state.db.session()
    s = next(gen)
    yield s
    gen.close()


def _actor(client, session, name, role):
    user, key = create_user(session, name, role)
    return Actor(client, user, key)


@pytest.fixture
def agent(client, session):
    return _actor(client, session, "Anna Agent", Role.agent)


@pytest.fixture
def agent2(client, session):
    return _actor(client, session, "Ben Agent", Role.agent)


@pytest.fixture
def reporter(client, session):
    return _actor(client, session, "Rita Reporter", Role.reporter)


@pytest.fixture
def other_reporter(client, session):
    return _actor(client, session, "Otto Other", Role.reporter)


@pytest.fixture
def new_ticket(reporter):
    def make(**overrides):
        body = {
            "title": "VPN does not connect",
            "description": "Since this morning the VPN client times out.",
            "category": "network",
            "priority": "high",
        } | overrides
        response = reporter.post("/tickets", json=body)
        assert response.status_code == 201, response.text
        return response.json()

    return make
