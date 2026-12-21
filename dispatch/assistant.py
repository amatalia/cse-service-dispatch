"""What the pipeline needs from an assistant. Implementations live in integrations/.

An assistant reads and proposes. It is handed message text and returns
structured values; it holds no mailbox, calendar, or SharePoint credential and
never chooses recipients.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from dispatch.models import Extraction, IntakeMessage, ProposedReply


class AssistantError(RuntimeError):
    """The assistant gave no usable answer. Never include message text in this."""


class Assistant(Protocol):
    name: str

    def extract(self, message: IntakeMessage, trace_id: str) -> Extraction: ...

    def draft_missing_info(
        self,
        message: IntakeMessage,
        known: Mapping[str, Any],
        missing: Sequence[str],
        trace_id: str,
    ) -> ProposedReply: ...
