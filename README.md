# EryzeOS

EryzeOS is a local-first operating system for Eryze Studio that turns Notion tasks
into controlled execution runs. This initial V1 foundation keeps SQLite as the
runtime source of truth and treats Notion as an operator-facing projection layer.

## Current V1 scope

- Notion task intake and Mission Control bootstrap
- SQLite-backed run ledger with replayable events
- Ollama planning, QA support, and memory summarization
- Local Codex builder wrapper with sandbox-copy execution
- Human approval gate before patch application
- Optional outbound Slack notifications

## Prerequisites

- Python 3.11+
- A local Codex runtime at `/Applications/Codex.app/Contents/Resources/codex`
- Ollama running at `http://localhost:11434`
- A Notion integration token with access to the configured parent page

## Environment

Copy `.env.example` to `.env` and fill in the required values.

Required:

- `NOTION_TOKEN`
- `NOTION_PARENT_PAGE_ID`

Optional:

- `SLACK_WEBHOOK_URL`
- `SLACK_SIGNING_SECRET`
- `ERYZE_HQ_PAGE_ID`
- `ERYZE_HQ_OS_PAGE_TITLE`

## Local development

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
uvicorn eryze_os.main:app --reload
```

## API surface

- `GET /health`
- `GET /mission-control`
- `GET /api/mission-control/snapshot`
- `POST /bootstrap/notion`
- `POST /poll/once`
- `POST /sync/external-projects`
- `POST /sync/hq/root`
- `POST /sync/hq/eryze-os`
- `POST /reports/daily-summary`
- `POST /tasks/intake`
- `POST /approvals/{approval_id}/resume`
- `POST /approvals/{approval_id}/reject`
- `POST /runs/{run_id}/replay`
- `POST /slack/commands`
- `POST /slack/interactions`

## Notes

- Slack notifications now support interactive approve/reject buttons when Slack
  interactivity is configured against `/slack/interactions`.
- `/mission-control` is the new operator UI. It reads Projects and Tasks from
  Notion, reads runs and approvals from the runtime store, and lets you drive
  intake and approvals from a web dashboard instead of operating out of Notion.
- Tasks now use a `Ready for Run` checkbox so you can capture intake notes in the
  canonical Tasks database without the orchestrator immediately picking them up.
- `POST /tasks/intake` is the fastest way to turn customer feedback or a feature
  request into a structured task that links to the right project and stores the
  raw notes on the task page.
- Slack slash commands are available through `/slack/commands` with the forms
  `/eryzeos summary`, `/eryzeos feedback Project | notes`,
  `/eryzeos feature Project | notes`, and `/eryzeos task Project | notes`.
- `POST /reports/daily-summary` and `scripts/daily_summary.py` generate a
  previous-day rundown grouped by Planner, Builder, Tester / Auditor, Memory,
  and approvals, with optional Slack posting.
- `POST /sync/hq/root` refreshes the Eryze HQ root as the active OS home and keeps
  the old `Eryze OS` page as a lightweight legacy note for old links.
- `POST /sync/hq/eryze-os` remains as a backward-compatible alias for the same HQ-root sync.
- Incoming webhooks remain outbound-only by themselves; two-way Slack requires
  a signing secret plus either a public Request URL or a future Socket Mode client.
- Telegram and WhatsApp are intentionally deferred.
- The current machine in this thread does not yet have Python 3.11 installed, so
  packaging targets 3.11 even if local execution has to wait for that runtime.

## Deployment

- `render.yaml` is included for a web deployment on Render.
- The hosted dashboard works best as a Notion-backed operator surface and intake tool.
- Local-only capabilities such as Codex execution, local repo inspection, and the
  SQLite runtime remain strongest on your own machine until the runtime store is moved
  to a shared service.
