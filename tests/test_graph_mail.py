"""The Graph reader, against a fake HTTP session (no network, no credential)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from dispatch.inboxes import get_inbox
from integrations.graph_mail import GRAPH, GraphMailSource
from integrations.mail import MailSourceError


class FakeResponse:
    def __init__(self, status: int, body: Any) -> None:
        self.status_code = status
        self._body = body

    def json(self) -> Any:
        return self._body


class FakeSession:
    def __init__(self, *responses: FakeResponse) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"url": url, **kwargs})
        return self.responses.pop(0)


ROW = {
    "internetMessageId": "<m1@example.test>",
    "conversationId": "conv-1",
    "receivedDateTime": "2026-12-14T15:02:00Z",
    "subject": "Breaker",
    "from": {"emailAddress": {"address": "facilities@example.test"}},
    "body": {"contentType": "text", "content": "Hello"},
}


def test_reads_pages_and_maps_fields() -> None:
    session = FakeSession(
        FakeResponse(200, {"value": [ROW], "@odata.nextLink": f"{GRAPH}/next"}),
        FakeResponse(200, {"value": [{**ROW, "internetMessageId": "<m2@example.test>"}]}),
    )
    source = GraphMailSource(token_provider=lambda: "token", session=session)  # type: ignore[arg-type]

    since = datetime(2026, 12, 14, tzinfo=UTC)
    messages = source.fetch_since(get_inbox("cseservice"), "cseservice@cseci.com", since)

    assert [m.source_message_id for m in messages] == ["<m1@example.test>", "<m2@example.test>"]
    assert messages[0].sender == "facilities@example.test"
    first = session.calls[0]
    assert first["url"] == f"{GRAPH}/users/cseservice@cseci.com/mailFolders/inbox/messages"
    assert first["params"]["$filter"] == "receivedDateTime ge 2026-12-14T00:00:00Z"
    assert session.calls[1]["params"] is None


def test_error_status_fails_loudly() -> None:
    session = FakeSession(FakeResponse(403, {"error": {}}))
    source = GraphMailSource(token_provider=lambda: "token", session=session)  # type: ignore[arg-type]
    with pytest.raises(MailSourceError, match="403"):
        source.fetch_since(get_inbox("cseservice"), "cseservice@cseci.com", None)


def test_message_without_sender_is_refused() -> None:
    session = FakeSession(FakeResponse(200, {"value": [{**ROW, "from": None}]}))
    source = GraphMailSource(token_provider=lambda: "token", session=session)  # type: ignore[arg-type]
    with pytest.raises(MailSourceError, match="sender"):
        source.fetch_since(get_inbox("cseservice"), "cseservice@cseci.com", None)
