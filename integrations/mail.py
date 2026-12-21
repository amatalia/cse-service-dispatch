"""Where intake comes from. Sources can only read."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Protocol

from dispatch.inboxes import InboxConfig
from dispatch.models import IntakeMessage


class MailSourceError(RuntimeError):
    """The source returned something this app does not understand."""


class MailSource(Protocol):
    def fetch_since(
        self, inbox: InboxConfig, address: str, since: datetime | None
    ) -> list[IntakeMessage]:
        """Messages received at or after `since`, oldest first. Overlap is fine."""
        ...


def parse_utc(value: object, what: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise MailSourceError(f"{what} is missing")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise MailSourceError(f"{what} is not an ISO-8601 timestamp") from None
    if parsed.tzinfo is None:
        raise MailSourceError(f"{what} has no timezone")
    return parsed


class FixtureMailSource:
    """Replays synthetic emails from JSON files. For tests and local runs."""

    REQUIRED = ("inbox", "message_id", "received_at", "from", "subject", "body")

    def __init__(self, directory: str | Path) -> None:
        self._directory = Path(directory)
        if not self._directory.is_dir():
            raise MailSourceError(f"fixture directory {self._directory} does not exist")

    def fetch_since(
        self, inbox: InboxConfig, address: str, since: datetime | None
    ) -> list[IntakeMessage]:
        messages = [m for m in self._load() if m.inbox_key == inbox.key]
        if since is not None:
            messages = [m for m in messages if m.received_at >= since]
        return sorted(messages, key=lambda m: (m.received_at, m.source_message_id))

    def _load(self) -> list[IntakeMessage]:
        return [self.read_file(path) for path in sorted(self._directory.glob("*.json"))]

    @classmethod
    def read_file(cls, path: Path) -> IntakeMessage:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise MailSourceError(f"{path.name}: expected a JSON object")
        missing = [key for key in cls.REQUIRED if not isinstance(raw.get(key), str)]
        if missing:
            raise MailSourceError(f"{path.name}: missing text fields {missing}")
        return IntakeMessage(
            inbox_key=raw["inbox"],
            source_message_id=raw["message_id"],
            conversation_key=raw.get("conversation_id") or None,
            received_at=parse_utc(raw["received_at"], f"{path.name}: received_at"),
            sender=raw["from"],
            subject=raw["subject"],
            body_text=raw["body"],
        )
