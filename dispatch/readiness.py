"""Pure rules: what a ticket still needs, and what a staged draft may contain."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from dispatch.models import FIELD_LABELS, DraftContent, Extraction

MAX_DRAFT_BODY_CHARS = 5000


class DraftRuleViolation(Exception):
    """A proposed draft broke a rule. The item fails and stays visible for retry."""


def clean_extraction(extraction: Extraction) -> dict[str, str | None]:
    """Blank or whitespace-only values count as not stated."""
    out: dict[str, str | None] = {}
    for name, value in extraction.model_dump().items():
        text = value.strip() if isinstance(value, str) else None
        out[name] = text or None
    return out


def merge_extraction(
    existing: Mapping[str, Any], new: Mapping[str, str | None]
) -> dict[str, Any]:
    """A later message fills gaps and corrects earlier values; it never erases them."""
    merged = dict(existing)
    for name, value in new.items():
        if value is not None or name not in merged:
            merged[name] = value
    return merged


def missing_fields(extraction: Mapping[str, Any], required: Sequence[str]) -> list[str]:
    unknown = [f for f in required if f not in FIELD_LABELS]
    if unknown:
        raise ValueError(f"required fields without a label: {unknown}")
    return [f for f in required if not extraction.get(f)]


def check_draft_rules(content: DraftContent, customer_email: str) -> None:
    """The assistant proposes; these checks decide whether the proposal may be staged."""
    if content.to != (customer_email,):
        raise DraftRuleViolation("draft recipients must be exactly the ticket's customer")
    if content.attachments:
        raise DraftRuleViolation("attachments are not enabled")
    if not content.subject.strip() or not content.body.strip():
        raise DraftRuleViolation("draft subject and body must not be empty")
    if len(content.body) > MAX_DRAFT_BODY_CHARS:
        raise DraftRuleViolation("draft body is too long")
