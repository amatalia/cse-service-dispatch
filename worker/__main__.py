"""Background worker: read each enabled inbox, then process the queue.

    python -m worker          # loop every POLL_INTERVAL_SECONDS
    python -m worker --once   # one pass, then exit
"""

from __future__ import annotations

import argparse
import logging
import time

from dotenv import load_dotenv
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from dispatch.assistant import Assistant
from dispatch.config import Settings
from dispatch.db import IntakeItem, make_engine, make_session_factory
from dispatch.inboxes import enabled_inboxes
from dispatch.pipeline import enqueue, process_item, queued_item_ids, record_failure
from integrations.mail import FixtureMailSource, MailSource
from integrations.rules_assistant import RulesAssistant

log = logging.getLogger("dispatch.worker")


def make_mail_source(settings: Settings) -> MailSource:
    if settings.mail_source == "graph":
        from integrations.graph_mail import GraphMailSource

        return GraphMailSource()
    return FixtureMailSource(settings.fixture_dir)


def run_once(
    sessions: sessionmaker[Session], source: MailSource, assistant: Assistant, settings: Settings
) -> dict[str, int]:
    counts = {"read": 0, "new": 0, "processed": 0, "failed": 0}

    for inbox, address in enabled_inboxes():
        with sessions() as session:
            # Re-read from the newest message already stored; enqueue skips repeats.
            since = session.scalar(
                select(func.max(IntakeItem.received_at)).where(IntakeItem.inbox_key == inbox.key)
            )
            messages = source.fetch_since(inbox, address, since)
            for message in messages:
                _, created = enqueue(session, message)
                counts["new"] += int(created)
            session.commit()
            counts["read"] += len(messages)

    with sessions() as session:
        item_ids = queued_item_ids(session)
    for item_id in item_ids:
        with sessions() as session:
            try:
                process_item(session, item_id, assistant)
                counts["processed"] += 1
            except Exception as exc:  # noqa: BLE001 - one bad item must not stop the rest
                session.rollback()
                record_failure(session, item_id, exc, max_attempts=settings.max_attempts)
                counts["failed"] += 1
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Service Dispatch worker")
    parser.add_argument("--once", action="store_true", help="run one pass and exit")
    args = parser.parse_args()

    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings.from_env()
    if not enabled_inboxes():
        raise SystemExit("No inbox is enabled. Set SERVICE_INBOX in .env (see .env.example).")

    sessions = make_session_factory(make_engine(settings.sqlalchemy_url))
    source = make_mail_source(settings)
    assistant = RulesAssistant()

    while True:
        counts = run_once(sessions, source, assistant, settings)
        log.info("pass complete %s", counts)
        if args.once:
            return
        time.sleep(settings.poll_interval_seconds)


if __name__ == "__main__":
    main()
