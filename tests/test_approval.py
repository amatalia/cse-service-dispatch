"""An approval covers one exact draft version; an edit needs approval again."""

from __future__ import annotations

import pytest

from dispatch.approval import StaleDraft, approve, edit_draft, has_valid_approval, stage_draft
from dispatch.db import DraftStatus, Ticket, make_engine, make_session_factory
from dispatch.models import KIND_REQUEST_MISSING_INFO, DraftContent

CUSTOMER = "facilities@example.test"


@pytest.fixture
def session():
    sessions = make_session_factory(make_engine("sqlite://"))
    with sessions() as s:
        yield s


def _ticket(session) -> Ticket:
    ticket = Ticket(inbox_key="cseservice", conversation_key="c1", customer_email=CUSTOMER,
                    subject="s", extraction={}, missing_fields=[])
    session.add(ticket)
    session.flush()
    return ticket


def _content(body: str = "Please send the jobsite address.") -> DraftContent:
    return DraftContent(kind=KIND_REQUEST_MISSING_INFO, to=(CUSTOMER,), subject="Re: s", body=body)


def test_approval_holds_for_the_version_reviewed(session) -> None:
    draft = stage_draft(session, _ticket(session), _content(), created_by="assistant:rules")
    approve(session, draft.id, draft.content_sha256, reviewer="reviewer@cseci.com")
    assert has_valid_approval(session, draft)


def test_edit_after_approval_invalidates_it(session) -> None:
    draft = stage_draft(session, _ticket(session), _content(), created_by="assistant:rules")
    approve(session, draft.id, draft.content_sha256, reviewer="reviewer@cseci.com")

    edited = edit_draft(session, draft.id, draft.content_sha256, "Re: s", "New wording.",
                        editor="reviewer@cseci.com")

    assert draft.status == DraftStatus.SUPERSEDED
    assert not has_valid_approval(session, draft)
    assert edited.version == 2 and edited.status == DraftStatus.PENDING_REVIEW
    assert not has_valid_approval(session, edited)


def test_cannot_approve_a_version_nobody_reviewed(session) -> None:
    draft = stage_draft(session, _ticket(session), _content(), created_by="assistant:rules")
    with pytest.raises(StaleDraft):
        approve(session, draft.id, "0" * 64, reviewer="reviewer@cseci.com")
