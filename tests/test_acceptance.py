"""First acceptance test from the brief: replay a fake service email with no
jobsite address. It should produce one ticket and one draft asking for the
address, with no send, booking, or production write."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select

from dispatch import actions
from dispatch.config import Settings
from dispatch.db import (
    Draft,
    DraftStatus,
    IntakeItem,
    Ticket,
    TicketStatus,
    make_engine,
    make_session_factory,
)
from integrations.mail import FixtureMailSource
from integrations.rules_assistant import RulesAssistant
from worker.__main__ import run_once

FIXTURES = Path(__file__).parent / "fixtures" / "emails"


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SERVICE_INBOX", "cseservice@cseci.com")
    monkeypatch.delenv("SPECIAL_SYSTEMS_INBOX", raising=False)
    monkeypatch.delenv("MONITORING_INBOX", raising=False)
    settings = Settings.from_env({"DATABASE_URL": "sqlite://", "FIXTURE_DIR": str(FIXTURES)})
    sessions = make_session_factory(make_engine(settings.sqlalchemy_url))
    return sessions, FixtureMailSource(FIXTURES), RulesAssistant(), settings


def _count(session, model) -> int:
    return session.scalar(select(func.count()).select_from(model))


def test_missing_address_gives_one_ticket_and_one_draft(world) -> None:
    sessions, source, assistant, settings = world

    counts = run_once(sessions, source, assistant, settings)
    assert counts == {"read": 1, "new": 1, "processed": 1, "failed": 0}

    with sessions() as session:
        ticket = session.scalars(select(Ticket)).one()
        assert ticket.status == TicketStatus.NEEDS_INFO
        assert ticket.missing_fields == ["jobsite_address"]
        assert ticket.extraction["contact_phone"] == "602-555-0147"

        draft = session.scalars(select(Draft)).one()
        assert draft.status == DraftStatus.PENDING_REVIEW
        assert draft.to_recipients == ["facilities@example.test"]
        assert "jobsite address" in draft.body


def test_replay_does_not_duplicate(world) -> None:
    sessions, source, assistant, settings = world
    run_once(sessions, source, assistant, settings)
    again = run_once(sessions, source, assistant, settings)

    assert again["new"] == 0
    with sessions() as session:
        assert _count(session, IntakeItem) == 1
        assert _count(session, Ticket) == 1
        assert _count(session, Draft) == 1


def test_nothing_can_be_sent_booked_or_written(world) -> None:
    sessions, source, assistant, settings = world
    run_once(sessions, source, assistant, settings)

    assert actions.ENABLED_ACTIONS == frozenset()
    with sessions() as session:
        draft = session.scalars(select(Draft)).one()
        for action in actions.ActionType:
            with pytest.raises(actions.ActionDisabled):
                actions.execute(session, draft, action, actor="test")
