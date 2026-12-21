"""The shared inboxes Dispatch knows about.

Every inbox uses the same ticket, review, and approval process. The mailbox
address comes from `.env`; an inbox whose variable is blank is off. Turning on
another inbox is a `.env` change, not a new workflow.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

# PROVISIONAL: which fields make a ticket ready is an open question for Vince
# and the coordinators.
_SERVICE_REQUIRED = ("customer_name", "contact_phone", "jobsite_address", "problem_description")


@dataclass(frozen=True)
class InboxConfig:
    key: str
    env_var: str  # holds the mailbox address
    department: str
    required_fields: tuple[str, ...]


INBOXES: dict[str, InboxConfig] = {
    i.key: i
    for i in (
        InboxConfig("cseservice", "SERVICE_INBOX", "Commercial Service", _SERVICE_REQUIRED),
        InboxConfig(
            "specialsystems", "SPECIAL_SYSTEMS_INBOX", "Special Systems", _SERVICE_REQUIRED
        ),
        InboxConfig(
            "lifesafetymonitoring", "MONITORING_INBOX", "Life Safety Monitoring",
            _SERVICE_REQUIRED,
        ),
    )
}


def get_inbox(key: str) -> InboxConfig:
    try:
        return INBOXES[key]
    except KeyError:
        raise LookupError(f"unknown inbox {key!r}") from None


def enabled_inboxes(env: Mapping[str, str] | None = None) -> list[tuple[InboxConfig, str]]:
    """(inbox, mailbox address) for every inbox with an address set in the environment."""
    env = os.environ if env is None else env
    enabled = []
    for inbox in INBOXES.values():
        address = env.get(inbox.env_var, "").strip().lower()
        if not address:
            continue
        if "@" not in address:
            raise ValueError(f"{inbox.env_var} is not an email address")
        enabled.append((inbox, address))
    return enabled
