"""HTTP layer: routing, auth and error mapping. Rules live in service.py."""

from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from . import service
from .db import Database, make_engine
from .models import Priority, Role, Status, Ticket, User
from .schemas import (
    Assign,
    CommentCreate,
    Stats,
    StatusChange,
    TicketCreate,
    TicketDetail,
    TicketOut,
    TicketPage,
)


def create_app(database_url: str | None = None) -> FastAPI:
    db = Database(make_engine(database_url))
    app = FastAPI(
        title="Helpdesk API",
        version="1.0.0",
        description="IT support tickets with roles, an SLA clock and a full audit trail.",
    )
    app.state.db = db

    def get_session():
        yield from db.session()

    SessionDep = Annotated[Session, Depends(get_session)]

    def current_user(
        session: SessionDep, x_api_key: Annotated[str | None, Header()] = None
    ) -> User:
        user = service.user_for_key(session, x_api_key) if x_api_key else None
        if user is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing or invalid X-API-Key")
        return user

    UserDep = Annotated[User, Depends(current_user)]

    @app.exception_handler(service.NotFound)
    async def not_found(_: Request, exc: service.NotFound):
        return JSONResponse({"detail": f"ticket {exc} not found"}, status_code=404)

    @app.exception_handler(service.Forbidden)
    async def forbidden(_: Request, exc: service.Forbidden):
        return JSONResponse({"detail": str(exc)}, status_code=403)

    @app.exception_handler(service.Conflict)
    async def conflict(_: Request, exc: service.Conflict):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    def out(ticket: Ticket, model=TicketOut):
        result = model.model_validate(ticket)
        result.overdue = service.is_overdue(ticket)
        return result

    @app.get("/health", tags=["meta"])
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/tickets", status_code=201, response_model=TicketDetail, tags=["tickets"])
    def create_ticket(body: TicketCreate, session: SessionDep, user: UserDep):
        return out(service.create_ticket(session, user, body), TicketDetail)

    @app.get("/tickets", response_model=TicketPage, tags=["tickets"])
    def list_tickets(
        session: SessionDep,
        user: UserDep,
        status_: Annotated[Status | None, Query(alias="status")] = None,
        priority: Priority | None = None,
        assignee_id: int | None = None,
        overdue: bool | None = None,
        q: Annotated[str | None, Query(max_length=100)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        items, total = service.list_tickets(
            session,
            user,
            status=status_,
            priority=priority,
            assignee_id=assignee_id,
            overdue=overdue,
            q=q,
            limit=limit,
            offset=offset,
        )
        return TicketPage(items=[out(t) for t in items], total=total, limit=limit, offset=offset)

    @app.get("/tickets/{key}", response_model=TicketDetail, tags=["tickets"])
    def get_ticket(key: str, session: SessionDep, user: UserDep):
        return out(service.get_ticket(session, key, user), TicketDetail)

    @app.post("/tickets/{key}/status", response_model=TicketDetail, tags=["tickets"])
    def change_status(key: str, body: StatusChange, session: SessionDep, user: UserDep):
        ticket = service.get_ticket(session, key, user)
        ticket = service.change_status(session, ticket, user, body.status, body.note)
        return out(ticket, TicketDetail)

    @app.post("/tickets/{key}/assign", response_model=TicketDetail, tags=["tickets"])
    def assign(key: str, body: Assign, session: SessionDep, user: UserDep):
        ticket = service.get_ticket(session, key, user)
        return out(service.assign(session, ticket, user, body.assignee_id), TicketDetail)

    @app.post(
        "/tickets/{key}/comments", status_code=201, response_model=TicketDetail, tags=["tickets"]
    )
    def comment(key: str, body: CommentCreate, session: SessionDep, user: UserDep):
        ticket = service.get_ticket(session, key, user)
        return out(service.add_comment(session, ticket, user, body.body), TicketDetail)

    @app.get("/stats", response_model=Stats, tags=["reporting"])
    def get_stats(session: SessionDep, user: UserDep):
        if user.role != Role.agent:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "only agents can see statistics")
        return service.stats(session)

    return app
