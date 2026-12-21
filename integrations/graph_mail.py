"""Read a shared inbox through Microsoft Graph. GET only.

Uses its own app registration (`DISPATCH_GRAPH_*`), not AI-Work's `GRAPH_*`
credential: that one carries broad mail grants, and separate names keep
anyone from widening Dispatch's access by pasting the other app's values.
The first release needs only application `Mail.Read`, limited by IT to the
service inbox. What the registration is actually granted is not verified yet.

This class has no method that sends, drafts, moves, or deletes mail, and
`_get` is its only route to the network. Keep it that way.
"""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import requests

from dispatch.inboxes import InboxConfig
from dispatch.models import IntakeMessage
from integrations.mail import MailSourceError, parse_utc

log = logging.getLogger("dispatch.graph_mail")

GRAPH = "https://graph.microsoft.com/v1.0"
SCOPE = "https://graph.microsoft.com/.default"
CREDENTIAL_VARIABLES = (
    "DISPATCH_GRAPH_TENANT_ID",
    "DISPATCH_GRAPH_CLIENT_ID",
    "DISPATCH_GRAPH_CLIENT_SECRET",
)
SELECT = "id,internetMessageId,conversationId,receivedDateTime,subject,from,body"
PAGE_SIZE = 25
MAX_PAGES = 40
TIMEOUT_SECONDS = 30


def app_token() -> str:
    """An app-only Graph token for the Dispatch registration."""
    from azure.identity import ClientSecretCredential

    missing = [name for name in CREDENTIAL_VARIABLES if not os.environ.get(name, "").strip()]
    if missing:
        raise MailSourceError(f"{', '.join(missing)} not set")
    credential = ClientSecretCredential(
        tenant_id=os.environ["DISPATCH_GRAPH_TENANT_ID"].strip(),
        client_id=os.environ["DISPATCH_GRAPH_CLIENT_ID"].strip(),
        client_secret=os.environ["DISPATCH_GRAPH_CLIENT_SECRET"].strip(),
    )
    return credential.get_token(SCOPE).token


class GraphMailSource:
    def __init__(
        self,
        token_provider: Callable[[], str] = app_token,
        session: requests.Session | None = None,
    ) -> None:
        self._token_provider = token_provider
        self._session = session or requests.Session()

    def fetch_since(
        self, inbox: InboxConfig, address: str, since: datetime | None
    ) -> list[IntakeMessage]:
        params: dict[str, str] | None = {
            "$select": SELECT,
            "$orderby": "receivedDateTime asc",
            "$top": str(PAGE_SIZE),
        }
        if since is not None and params is not None:
            stamp = since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            params["$filter"] = f"receivedDateTime ge {stamp}"
        url: str | None = f"{GRAPH}/users/{address}/mailFolders/inbox/messages"

        messages: list[IntakeMessage] = []
        for _ in range(MAX_PAGES):
            if url is None:
                return messages
            page = self._get(url, params)
            rows = page.get("value")
            if not isinstance(rows, list):
                raise MailSourceError("Graph response has no 'value' list")
            messages.extend(_to_message(inbox, row) for row in rows)
            next_link = page.get("@odata.nextLink")
            if next_link is not None and not (
                isinstance(next_link, str) and next_link.startswith(GRAPH + "/")
            ):
                raise MailSourceError("Graph returned an unexpected next link")
            url, params = next_link, None  # the next link already carries the query
        if url is not None:
            raise MailSourceError(f"more than {MAX_PAGES} pages; refusing to read a partial inbox")
        return messages

    def _get(self, url: str, params: dict[str, str] | None) -> dict[str, Any]:
        request_id = str(uuid.uuid4())  # sent to Graph and logged, to match the two up
        response = self._session.get(
            url,
            params=params,
            headers={
                "Authorization": f"Bearer {self._token_provider()}",
                "Prefer": 'outlook.body-content-type="text"',
                "client-request-id": request_id,
            },
            timeout=TIMEOUT_SECONDS,
        )
        log.info("graph GET status=%s client-request-id=%s", response.status_code, request_id)
        if response.status_code != 200:
            raise MailSourceError(
                f"Graph answered {response.status_code} (client-request-id {request_id})"
            )
        body = response.json()
        if not isinstance(body, dict):
            raise MailSourceError("Graph response is not a JSON object")
        return body


def _to_message(inbox: InboxConfig, row: Any) -> IntakeMessage:
    if not isinstance(row, dict):
        raise MailSourceError("Graph message is not an object")
    message_id = row.get("internetMessageId")
    if not isinstance(message_id, str) or not message_id:
        raise MailSourceError("Graph message has no internetMessageId")
    sender = ((row.get("from") or {}).get("emailAddress") or {}).get("address")
    if not isinstance(sender, str) or "@" not in sender:
        raise MailSourceError("Graph message has no sender address")
    body = row.get("body")
    if not isinstance(body, dict) or not isinstance(body.get("content"), str):
        raise MailSourceError("Graph message has no body content")
    conversation = row.get("conversationId")
    subject = row.get("subject")
    return IntakeMessage(
        inbox_key=inbox.key,
        source_message_id=message_id,
        conversation_key=conversation if isinstance(conversation, str) and conversation else None,
        received_at=parse_utc(row.get("receivedDateTime"), "receivedDateTime"),
        sender=sender,
        subject=subject if isinstance(subject, str) else "",
        body_text=body["content"],
    )
