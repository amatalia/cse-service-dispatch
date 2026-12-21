"""Database tables. Postgres on Railway; SQLite for tests and local runs.

Tables are created at startup with `create_all`. Add migrations once the
schema settles.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    Engine,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator

from dispatch.models import DraftContent, IntakeMessage


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_trace_id() -> str:
    return uuid.uuid4().hex


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware UTC datetimes on every backend (SQLite drops tzinfo)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime; pass timezone-aware UTC values")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class Base(DeclarativeBase):
    pass


class TicketStatus:
    NEEDS_INFO = "needs_info"
    READY = "ready"


class ItemStatus:
    QUEUED = "queued"
    DONE = "done"
    FAILED = "failed"  # out of attempts; needs a person


class DraftStatus:
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (UniqueConstraint("inbox_key", "conversation_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Follows the ticket through logs and Graph calls. Safe to log.
    trace_id: Mapped[str] = mapped_column(String(32), unique=True, default=new_trace_id)
    inbox_key: Mapped[str] = mapped_column(String(64))
    conversation_key: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), default=TicketStatus.NEEDS_INFO)
    customer_email: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(Text)
    extraction: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    missing_fields: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class IntakeItem(Base):
    """One source message. Doubles as the work queue row for that message."""

    __tablename__ = "intake_items"
    __table_args__ = (UniqueConstraint("inbox_key", "source_message_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    inbox_key: Mapped[str] = mapped_column(String(64))
    source_message_id: Mapped[str] = mapped_column(String(512))
    conversation_key: Mapped[str | None] = mapped_column(String(255))
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("tickets.id"))
    received_at: Mapped[datetime] = mapped_column(UTCDateTime)
    sender: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(Text)
    body_text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default=ItemStatus.QUEUED, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    def to_message(self) -> IntakeMessage:
        return IntakeMessage(
            inbox_key=self.inbox_key,
            source_message_id=self.source_message_id,
            conversation_key=self.conversation_key,
            received_at=self.received_at,
            sender=self.sender,
            subject=self.subject,
            body_text=self.body_text,
        )


class Draft(Base):
    """One immutable version of a proposed action. Edits create a new row."""

    __tablename__ = "drafts"
    __table_args__ = (UniqueConstraint("ticket_id", "kind", "version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    kind: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    to_recipients: Mapped[list[str]] = mapped_column(JSON)
    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    attachments: Mapped[list[str]] = mapped_column(JSON, default=list)
    content_sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default=DraftStatus.PENDING_REVIEW, index=True)
    created_by: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    def content(self) -> DraftContent:
        return DraftContent(
            kind=self.kind,
            to=tuple(self.to_recipients),
            subject=self.subject,
            body=self.body,
            attachments=tuple(self.attachments),
        )


class Approval(Base):
    """A reviewer's decision on one draft version, bound to that version's hash."""

    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    draft_id: Mapped[int] = mapped_column(ForeignKey("drafts.id"), unique=True)
    decision: Mapped[str] = mapped_column(String(32))
    reviewer: Mapped[str] = mapped_column(String(320))
    content_sha256: Mapped[str] = mapped_column(String(64))
    decided_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AuditEvent(Base):
    """Append-only history. Never put message bodies in `detail`."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    trace_id: Mapped[str | None] = mapped_column(String(32), index=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("tickets.id"), index=True)
    actor: Mapped[str] = mapped_column(String(320))
    event: Mapped[str] = mapped_column(String(64))
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


def audit(
    session: Session, ticket: Ticket | None, actor: str, event: str, **detail: Any
) -> None:
    session.add(
        AuditEvent(
            trace_id=ticket.trace_id if ticket else None,
            ticket_id=ticket.id if ticket else None,
            actor=actor,
            event=event,
            detail=detail,
        )
    )


def make_engine(url: str) -> Engine:
    if url in ("sqlite://", "sqlite:///:memory:"):
        engine = create_engine(
            url, connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
    else:
        engine = create_engine(url, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
