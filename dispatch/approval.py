"""Draft versions and approvals.

An approval covers one immutable draft version, identified by its content
hash (kind, recipients, subject, body, attachments). Any change creates a new
version, and the old approval no longer applies.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from dispatch.db import Approval, Draft, DraftStatus, Ticket, audit
from dispatch.models import DraftContent
from dispatch.readiness import check_draft_rules


class StaleDraft(Exception):
    """The reviewer acted on a version that is no longer the current one."""


def current_draft(session: Session, ticket_id: int, kind: str) -> Draft | None:
    return session.scalars(
        select(Draft)
        .where(Draft.ticket_id == ticket_id, Draft.kind == kind)
        .order_by(Draft.version.desc())
        .limit(1)
    ).first()


def stage_draft(session: Session, ticket: Ticket, content: DraftContent, created_by: str) -> Draft:
    """Stage `content` as the current version. Same content again is a no-op."""
    previous = current_draft(session, ticket.id, content.kind)
    digest = content.sha256()
    live = (DraftStatus.PENDING_REVIEW, DraftStatus.APPROVED)
    if previous is not None and previous.content_sha256 == digest and previous.status in live:
        return previous
    if previous is not None:
        _supersede(session, ticket, previous, actor=created_by)
    draft = Draft(
        ticket_id=ticket.id,
        kind=content.kind,
        version=(previous.version + 1) if previous else 1,
        to_recipients=list(content.to),
        subject=content.subject,
        body=content.body,
        attachments=list(content.attachments),
        content_sha256=digest,
        status=DraftStatus.PENDING_REVIEW,
        created_by=created_by,
    )
    session.add(draft)
    session.flush()
    audit(session, ticket, created_by, "draft_staged", draft_id=draft.id, version=draft.version,
          content_sha256=digest)
    return draft


def supersede_open_drafts(session: Session, ticket: Ticket, kind: str, actor: str) -> None:
    draft = current_draft(session, ticket.id, kind)
    if draft is not None:
        _supersede(session, ticket, draft, actor)


def edit_draft(
    session: Session, draft_id: int, expected_sha256: str, subject: str, body: str, editor: str
) -> Draft:
    """A reviewer's edit becomes a new version that needs its own approval."""
    draft, ticket = _load_current(session, draft_id, expected_sha256)
    content = DraftContent(
        kind=draft.kind,
        to=tuple(draft.to_recipients),
        subject=subject.strip(),
        body=body.strip(),
        attachments=tuple(draft.attachments),
    )
    check_draft_rules(content, ticket.customer_email)
    return stage_draft(session, ticket, content, created_by=editor)


def approve(session: Session, draft_id: int, expected_sha256: str, reviewer: str) -> Approval:
    """Approve exactly the version the reviewer saw. Nothing is executed here."""
    return _decide(session, draft_id, expected_sha256, reviewer, DraftStatus.APPROVED)


def reject(session: Session, draft_id: int, expected_sha256: str, reviewer: str) -> Approval:
    return _decide(session, draft_id, expected_sha256, reviewer, DraftStatus.REJECTED)


def has_valid_approval(session: Session, draft: Draft) -> bool:
    if draft.status != DraftStatus.APPROVED:
        return False
    if draft.content().sha256() != draft.content_sha256:
        return False
    current = current_draft(session, draft.ticket_id, draft.kind)
    if current is None or current.id != draft.id:
        return False
    approval = session.scalars(select(Approval).where(Approval.draft_id == draft.id)).first()
    return (
        approval is not None
        and approval.decision == DraftStatus.APPROVED
        and approval.content_sha256 == draft.content_sha256
    )


def _decide(
    session: Session, draft_id: int, expected_sha256: str, reviewer: str, decision: str
) -> Approval:
    draft, ticket = _load_current(session, draft_id, expected_sha256)
    if draft.status != DraftStatus.PENDING_REVIEW:
        raise StaleDraft(f"draft {draft_id} is {draft.status}, not pending review")
    draft.status = decision
    approval = Approval(
        draft_id=draft.id, decision=decision, reviewer=reviewer, content_sha256=draft.content_sha256
    )
    session.add(approval)
    audit(session, ticket, reviewer, f"draft_{decision}", draft_id=draft.id, version=draft.version,
          content_sha256=draft.content_sha256)
    return approval


def _load_current(session: Session, draft_id: int, expected_sha256: str) -> tuple[Draft, Ticket]:
    draft = session.get(Draft, draft_id, with_for_update=True)
    if draft is None:
        raise LookupError(f"draft {draft_id} not found")
    current = current_draft(session, draft.ticket_id, draft.kind)
    if current is None or current.id != draft.id:
        raise StaleDraft(f"draft {draft_id} has been replaced by a newer version")
    if draft.status == DraftStatus.SUPERSEDED:
        raise StaleDraft(f"draft {draft_id} was superseded")
    if draft.content_sha256 != expected_sha256 or draft.content().sha256() != expected_sha256:
        raise StaleDraft(f"draft {draft_id} content does not match what was reviewed")
    ticket = session.get(Ticket, draft.ticket_id)
    if ticket is None:
        raise LookupError(f"ticket {draft.ticket_id} not found")
    return draft, ticket


def _supersede(session: Session, ticket: Ticket, draft: Draft, actor: str) -> None:
    if draft.status not in (DraftStatus.PENDING_REVIEW, DraftStatus.APPROVED):
        return
    was_approved = draft.status == DraftStatus.APPROVED
    draft.status = DraftStatus.SUPERSEDED
    audit(session, ticket, actor, "draft_superseded", draft_id=draft.id, version=draft.version,
          approval_invalidated=was_approved)
