"""Internal review queue API. Read only for now.

    uvicorn web.api:app --reload

There is no sign-in yet, so this exposes no approve, edit, or send routes.
Add Entra sign-in (as in PCO_Automation) before adding any route that changes
a draft, and run it on an internal address only until then.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Any

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from dispatch.config import Settings
from dispatch.db import Draft, IntakeItem, ItemStatus, Ticket, make_engine, make_session_factory

_sessions: sessionmaker[Session] | None = None


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    global _sessions
    load_dotenv()
    settings = Settings.from_env()
    _sessions = make_session_factory(make_engine(settings.sqlalchemy_url))
    yield


app = FastAPI(title="CSE Service Dispatch", lifespan=_lifespan)


def get_session() -> Iterator[Session]:
    if _sessions is None:
        raise RuntimeError("database is not initialised")
    with _sessions() as session:
        yield session


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/tickets")
def list_tickets(session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    tickets = session.scalars(select(Ticket).order_by(Ticket.created_at.desc())).all()
    return [_ticket(t) for t in tickets]


@app.get("/api/tickets/{ticket_id}")
def get_ticket(ticket_id: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    ticket = session.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    drafts = session.scalars(
        select(Draft).where(Draft.ticket_id == ticket.id).order_by(Draft.kind, Draft.version)
    ).all()
    return {**_ticket(ticket), "extraction": ticket.extraction, "drafts": [_draft(d) for d in drafts]}


@app.get("/api/failed-items")
def failed_items(session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    items = session.scalars(select(IntakeItem).where(IntakeItem.status == ItemStatus.FAILED)).all()
    return [
        {"id": i.id, "inbox": i.inbox_key, "attempts": i.attempts, "last_error": i.last_error}
        for i in items
    ]


def _ticket(t: Ticket) -> dict[str, Any]:
    return {
        "id": t.id,
        "trace_id": t.trace_id,
        "inbox": t.inbox_key,
        "status": t.status,
        "customer_email": t.customer_email,
        "subject": t.subject,
        "missing_fields": t.missing_fields,
        "created_at": t.created_at.isoformat(),
    }


def _draft(d: Draft) -> dict[str, Any]:
    return {
        "id": d.id,
        "kind": d.kind,
        "version": d.version,
        "status": d.status,
        "to": d.to_recipients,
        "subject": d.subject,
        "body": d.body,
        "content_sha256": d.content_sha256,
    }
