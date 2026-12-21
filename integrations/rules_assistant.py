"""A deterministic stand-in for Claude so the pipeline runs end to end.

It reads labelled lines ("Phone: ...") and a few obvious patterns. Good enough
for synthetic fixtures, not for real mail. Claude replaces this behind the
same `dispatch.assistant.Assistant` interface.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from dispatch.models import FIELD_LABELS, Extraction, IntakeMessage, ProposedReply

_PHONE = re.compile(r"\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b")
_STREET = re.compile(
    r"\b\d{1,6}\s+[A-Za-z0-9 .]+?\s"
    r"(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Boulevard|Dr|Drive|Ln|Lane|Way|Pkwy|Ct)\b[^\n]*",
    re.IGNORECASE,
)
_SIGN_OFF = re.compile(r"^(?:thanks|thank you|regards|best|sincerely)[,!.]?\s*$", re.IGNORECASE)


def _labelled(body: str, *labels: str) -> str | None:
    for label in labels:
        match = re.search(rf"^\s*{label}\s*:\s*(.+)$", body, re.IGNORECASE | re.MULTILINE)
        if match:
            return match.group(1).strip()
    return None


def _signature_name(body: str) -> str | None:
    lines = [line.strip() for line in body.splitlines()]
    for index, line in enumerate(lines):
        if _SIGN_OFF.match(line):
            following = [candidate for candidate in lines[index + 1 :] if candidate]
            return following[0] if following else None
    return None


class RulesAssistant:
    name = "rules"

    def extract(self, message: IntakeMessage, trace_id: str) -> Extraction:
        body = message.body_text
        phone = _PHONE.search(body)
        street = _STREET.search(body)
        opening = next((p.strip() for p in body.split("\n\n") if p.strip()), "")
        return Extraction(
            customer_name=_labelled(body, "name", "company") or _signature_name(body),
            contact_phone=_labelled(body, "phone", "callback")
            or (phone.group(0) if phone else None),
            jobsite_address=_labelled(body, "jobsite address", "jobsite", "site address", "address")
            or (street.group(0).strip() if street else None),
            problem_description=_labelled(body, "problem", "issue") or opening[:500] or None,
        )

    def draft_missing_info(
        self,
        message: IntakeMessage,
        known: Mapping[str, Any],
        missing: Sequence[str],
        trace_id: str,
    ) -> ProposedReply:
        subject = message.subject.strip() or "your service request"
        if not subject.lower().startswith("re:"):
            subject = f"Re: {subject}"
        needed = "\n".join(f"- {FIELD_LABELS[field]}" for field in missing)
        body = (
            "Hello,\n\n"
            "Thank you for contacting CSE service. Before we can schedule your "
            "request, we still need:\n\n"
            f"{needed}\n\n"
            "Please reply to this email with that information.\n\n"
            "Thank you,\nCSE Service"
        )
        return ProposedReply(subject=subject, body=body)
