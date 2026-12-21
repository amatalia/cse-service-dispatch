# CSE Service Dispatch (starter)

Reads a shared service inbox, makes one ticket per request, flags missing
details, and stages a reply draft for a person to review. Nothing is sent,
booked, or written to SharePoint/Excel: every action is off in
`dispatch/actions.py`.

Stack follows PCO_Automation: Python 3.11, FastAPI, Microsoft Graph (app-only,
`azure-identity`), with Postgres on Railway (SQLite locally).

## Run

```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
cp .env.example .env          # then fill in

.venv/Scripts/python.exe -m pytest                         # tests
.venv/Scripts/python.exe -m worker --once                  # read inbox, process queue
.venv/Scripts/python.exe -m uvicorn web.api:app --reload   # review queue API
```

With `MAIL_SOURCE=fixture` (the default) the worker replays the synthetic
emails in `tests/fixtures/emails/`, so no Graph access is needed.

## Layout

| Folder | What it holds |
|---|---|
| `dispatch/` | Ticket, draft, and approval rules; the database tables; settings |
| `integrations/` | Mail sources (fixture, Graph read-only) and the stand-in assistant |
| `worker/` | `python -m worker`: poll inboxes, process the queue |
| `web/` | Read-only API: `/api/tickets`, `/api/tickets/{id}`, `/api/failed-items` |
| `tests/` | Acceptance test and synthetic fixtures |

## Inboxes

Addresses live in `.env` (`SERVICE_INBOX`, `SPECIAL_SYSTEMS_INBOX`,
`MONITORING_INBOX`); a blank one is off. Department names and the fields a
ticket needs are in `dispatch/inboxes.py`.

## Not built yet

- Entra sign-in, then approve and edit routes in `web/`
- Claude in place of `integrations/rules_assistant.py` (needs an approved endpoint)
- Any send, booking, or SharePoint/Excel write
