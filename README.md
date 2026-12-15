# Helpdesk API

[![ci](https://github.com/Sornex/helpdesk-api/actions/workflows/ci.yml/badge.svg)](https://github.com/Sornex/helpdesk-api/actions/workflows/ci.yml)

A REST API for IT support tickets, built with FastAPI and SQLAlchemy.
Reporters open tickets and comment; agents assign, move tickets through a
fixed workflow and see team statistics. Every ticket has an SLA deadline
based on its priority, and every change is written to the ticket's history.

It is the backend counterpart to
[ops-support-agent](https://github.com/Sornex/ops-support-agent), my AI support
agent, which today stores tickets as JSON files. The ticket IDs (`TCK-0001`),
categories and priorities match, so the agent's `create_ticket` tool can be
pointed at this API.

## What it does

- **Two roles, enforced on the server.** Reporters see and comment only on
  their own tickets. Agents see everything, assign tickets and change status.
- **A real workflow, not a free-text status.** Allowed moves are defined in one
  table; anything else is rejected with `409 Conflict`.
- **SLA clock.** Critical 4 h, high 8 h, medium 2 days, low 5 days. While a
  ticket is `waiting` for the reporter the clock is paused, and the deadline is
  pushed back by the time spent waiting.
- **Audit trail.** Comments, status changes and assignments are stored as
  append-only events with author and time.
- **Search, filters, paging.** `status`, `priority`, `assignee_id`, `overdue`,
  free-text `q`; results are sorted by deadline, most urgent first.
- **Statistics** for agents: open tickets per priority, overdue count, tickets
  resolved in the last 7 days, median resolution time.

## Workflow

```mermaid
stateDiagram-v2
    [*] --> open
    open --> in_progress
    open --> resolved
    open --> closed: duplicate / spam
    in_progress --> waiting: question to reporter
    waiting --> in_progress: SLA clock resumes
    in_progress --> resolved
    waiting --> resolved
    resolved --> closed
    resolved --> in_progress: reopen
    closed --> [*]
```

## Architecture

```mermaid
flowchart LR
    C[Client / ops-support-agent] -->|X-API-Key| A[app.py<br/>routes, auth, error mapping]
    A --> S[service.py<br/>rules: workflow, SLA, permissions]
    S --> M[models.py<br/>SQLAlchemy tables]
    M --> D[(SQLite / any SQL database)]
```

The HTTP layer only translates requests and maps errors to status codes. The
rules live in `service.py` and raise plain exceptions (`NotFound`, `Forbidden`,
`Conflict`), so they can be tested without HTTP.

## Design decisions

- **API keys are hashed.** Only a SHA-256 hash is stored; the key is printed
  once when the user is created.
- **404 instead of 403 for other people's tickets.** A reporter cannot find out
  which ticket numbers exist.
- **UTC everywhere.** SQLite forgets time zones, so responses re-attach UTC
  explicitly. Every timestamp in the API ends in `Z`.
- **Waiting is not overdue.** A ticket blocked on the reporter should not count
  against the team, so the deadline moves instead of the ticket breaching.
- **SQLite by default, no lock-in.** Set `HELPDESK_DATABASE_URL` to any
  SQLAlchemy URL (for example PostgreSQL) to switch databases.

## Run it

Requires Python 3.11+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

helpdesk create-user "Anna Agent" agent        # prints an API key once
helpdesk create-user "Rita Reporter" reporter
helpdesk serve                                  # http://127.0.0.1:8000/docs
```

Or with Docker:

```bash
docker build -t helpdesk-api .
docker run -p 8000:8000 -v helpdesk-data:/data helpdesk-api
docker exec -it <container> helpdesk create-user "Anna Agent" agent
```

Interactive API docs (OpenAPI) are at `/docs`. Example requests are in
[`requests.http`](requests.http).

```bash
curl -X POST localhost:8000/tickets -H "X-API-Key: $REPORTER_KEY" \
  -H "Content-Type: application/json" \
  -d '{"title":"VPN does not connect","description":"Timeout since 9:00","category":"network","priority":"high"}'
```

## Endpoints

| Method | Path | Who | Purpose |
|---|---|---|---|
| `GET` | `/health` | anyone | Liveness check |
| `POST` | `/tickets` | reporter, agent | Open a ticket |
| `GET` | `/tickets` | reporter (own), agent | List with filters and paging |
| `GET` | `/tickets/{key}` | reporter (own), agent | Ticket with full history |
| `POST` | `/tickets/{key}/comments` | reporter (own), agent | Add a comment |
| `POST` | `/tickets/{key}/status` | agent | Move through the workflow |
| `POST` | `/tickets/{key}/assign` | agent | Assign to an agent or unassign |
| `GET` | `/stats` | agent | Team statistics |

## Tests

```bash
pytest --cov=helpdesk
ruff check . && ruff format --check .
```

46 tests, about 99 % line coverage. They cover permissions, every illegal
workflow move, the SLA pause, overdue detection and statistics. Time-dependent
cases move a ticket's timestamps into the past instead of sleeping. CI runs
the suite on Python 3.11 to 3.13, then builds the Docker image and checks
`/health` inside the container.

## License

MIT
