"""Plain value types passed between the pipeline and the adapters."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ConfigDict

FIELD_LABELS: dict[str, str] = {
    "customer_name": "your name or company name",
    "contact_phone": "a phone number where we can reach you",
    "jobsite_address": "the jobsite address",
    "problem_description": "a short description of the problem",
}

KIND_REQUEST_MISSING_INFO = "request_missing_info"


@dataclass(frozen=True)
class IntakeMessage:
    """One item read from a shared inbox."""

    inbox_key: str
    source_message_id: str
    conversation_key: str | None
    received_at: datetime
    sender: str
    subject: str
    body_text: str


class Extraction(BaseModel):
    """What the assistant read out of an intake item. None means not stated."""

    model_config = ConfigDict(extra="forbid")

    customer_name: str | None = None
    contact_phone: str | None = None
    jobsite_address: str | None = None
    problem_description: str | None = None


class ProposedReply(BaseModel):
    """Subject and body only. Recipients are set by the pipeline, never by the assistant."""

    model_config = ConfigDict(extra="forbid")

    subject: str
    body: str


@dataclass(frozen=True)
class DraftContent:
    """Everything an approval covers. Changing any field changes the hash."""

    kind: str
    to: tuple[str, ...]
    subject: str
    body: str
    attachments: tuple[str, ...] = ()

    def sha256(self) -> str:
        canonical = json.dumps(
            {
                "kind": self.kind,
                "to": list(self.to),
                "subject": self.subject,
                "body": self.body,
                "attachments": list(self.attachments),
            },
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
