"""Read an intake item -> one ticket -> extract -> stage a draft for review.

The intake_items table is the work queue. Every step is safe to repeat: the
same source message never becomes a second item, a retried item never becomes
a second ticket, and identical draft content never becomes a second version.

Logs carry trace ids and counts only. Never log subjects, senders, or bodies.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from dispatch.approval import stage_draft, supersede_open_drafts
from dispatch.assistant import Assistant
from dispatch.db import IntakeItem, ItemStatus, Ticket, TicketStatus, audit
from dispatch.inboxes import get_inbox
from dispatch.models import KIND_REQUEST_MISSING_INFO, DraftContent, IntakeMessage
from dispatch.readiness import (
    check_draft_rules,
    clean_extraction,
    merge_extraction,
    missing_fields,
)

log = logging.getLogger("dispatch.pipeline")

SYSTEM_ACTOR = "dispatch-worker"


def enqueue(session: Session, message: IntakeMessage) -> tuple[IntakeItem, bool]:
    """Record a source message once. Returns (item, created)."""
    get_inbox(message.inbox_key)
    if not message.source_message_id.strip():
        raise ValueError("intake message has no source message id")
    if "@" not in message.sender:
        raise ValueError("intake message has no sender address")
    if message.received_at.tzinfo is None:
        raise ValueError("intake message received_at must be timezone-aware")

    existing = session.scalars(
        select(IntakeItem).where(
            IntakeItem.inbox_key == message.inbox_key,
            IntakeItem.source_message_id == message.source_message_id,
        )
    ).first()
    if existing is not None:
        return existing, False

    item = IntakeItem(
        inbox_key=message.inbox_key,
        source_message_id=message.source_message_id,
        conversation_key=message.conversation_key or None,
        received_at=message.received_at,
        sender=message.sender.strip().lower(),
        subject=message.subject,
        body_text=message.body_text,
    )
    session.add(item)
    session.flush()
    return item, True


def queued_item_ids(session: Session) -> list[int]:
    """Items waiting for work, oldest first. Assumes a single worker."""
    return list(
        session.scalars(
            select(IntakeItem.id)
            .where(IntakeItem.status == ItemStatus.QUEUED)
            .order_by(IntakeItem.received_at, IntakeItem.id)
        )
    )


def process_item(session: Session, item_id: int, assistant: Assistant) -> Ticket:
    """Process one item in a single transaction. Commits on success."""
    item = session.get(IntakeItem, item_id)
    if item is None:
        raise LookupError(f"intake item {item_id} not found")
    inbox = get_inbox(item.inbox_key)
    message = item.to_message()

    ticket, created = _find_or_create_ticket(session, item)
    item.ticket_id = ticket.id
    audit(session, ticket, SYSTEM_ACTOR, "ticket_created" if created else "ticket_updated",
          item_id=item.id)

    proposed = clean_extraction(assistant.extract(message, ticket.trace_id))
    known = merge_extraction(ticket.extraction, proposed)
    missing = missing_fields(known, inbox.required_fields)
    ticket.extraction = known
    ticket.missing_fields = missing

    if missing:
        ticket.status = TicketStatus.NEEDS_INFO
        reply = assistant.draft_missing_info(message, known, missing, ticket.trace_id)
        content = DraftContent(
            kind=KIND_REQUEST_MISSING_INFO,
            to=(ticket.customer_email,),
            subject=reply.subject.strip(),
            body=reply.body.strip(),
        )
        check_draft_rules(content, ticket.customer_email)
        stage_draft(session, ticket, content, created_by=f"assistant:{assistant.name}")
    else:
        ticket.status = TicketStatus.READY
        supersede_open_drafts(session, ticket, KIND_REQUEST_MISSING_INFO, actor=SYSTEM_ACTOR)

    item.status = ItemStatus.DONE
    item.last_error = None
    session.commit()
    log.info("processed item=%s trace=%s status=%s missing=%d",
             item.id, ticket.trace_id, ticket.status, len(missing))
    return ticket


def record_failure(
    session: Session, item_id: int, error: BaseException, *, max_attempts: int
) -> None:
    """Call after rolling back a failed process_item. The item is retried on the
    next pass until it runs out of attempts, then parked as failed for a person."""
    item = session.get(IntakeItem, item_id)
    if item is None:
        raise LookupError(f"intake item {item_id} not found")
    item.attempts += 1
    item.last_error = f"{type(error).__name__}: {error}"[:1000]
    if item.attempts >= max_attempts:
        item.status = ItemStatus.FAILED
    session.commit()
    # The class name only: an exception message can quote the input it choked on.
    log.warning("item=%s failed attempt=%d status=%s error=%s",
                item.id, item.attempts, item.status, type(error).__name__)


def _find_or_create_ticket(session: Session, item: IntakeItem) -> tuple[Ticket, bool]:
    if item.ticket_id is not None:
        ticket = session.get(Ticket, item.ticket_id)
        if ticket is not None:
            return ticket, False
    if item.conversation_key:
        ticket = session.scalars(
            select(Ticket).where(
                Ticket.inbox_key == item.inbox_key,
                Ticket.conversation_key == item.conversation_key,
            )
        ).first()
        if ticket is not None:
            return ticket, False
    ticket = Ticket(
        inbox_key=item.inbox_key,
        conversation_key=item.conversation_key,
        customer_email=item.sender,
        subject=item.subject,
        extraction={},
        missing_fields=[],
    )
    session.add(ticket)
    session.flush()
    return ticket, True
