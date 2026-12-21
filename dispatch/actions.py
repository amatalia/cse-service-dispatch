"""The execute step. In the first version nothing is enabled, so nothing runs.

Enabling an action is a deliberate code change: add it to ENABLED_ACTIONS and
register an executor in the same reviewed change. It is intentionally not an
environment variable.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum

from sqlalchemy.orm import Session

from dispatch.approval import has_valid_approval
from dispatch.db import Draft, Ticket, audit


class ActionType(StrEnum):
    SEND_EMAIL = "send_email"
    CREATE_OUTLOOK_DRAFT = "create_outlook_draft"
    BOOK_CALENDAR = "book_calendar"
    WRITE_SHAREPOINT = "write_sharepoint"
    WRITE_WORKBOOK = "write_workbook"


ENABLED_ACTIONS: frozenset[ActionType] = frozenset()

Executor = Callable[[Draft], str]
EXECUTORS: dict[ActionType, Executor] = {}


class ActionDisabled(Exception):
    pass


class NotApproved(Exception):
    pass


def execute(session: Session, draft: Draft, action: ActionType, actor: str) -> str:
    """Run an enabled action for a draft whose current version is approved."""
    if action not in ENABLED_ACTIONS:
        raise ActionDisabled(f"{action.value} is not enabled")
    if not has_valid_approval(session, draft):
        raise NotApproved(f"draft {draft.id} has no approval for its current content")
    executor = EXECUTORS.get(action)
    if executor is None:
        raise ActionDisabled(f"{action.value} has no executor")
    outcome = executor(draft)
    audit(session, session.get(Ticket, draft.ticket_id), actor, "action_executed",
          action=action.value, draft_id=draft.id, content_sha256=draft.content_sha256,
          outcome=outcome)
    return outcome
