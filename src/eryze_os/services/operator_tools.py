from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from eryze_os.config import Settings
from eryze_os.integrations.notion import NotionClient
from eryze_os.integrations.slack import SlackClient
from eryze_os.runtime.models import ApprovalStatus, RunEvent, RunRecord
from eryze_os.runtime.store import RuntimeStore
from eryze_os.services.external_projects import DEFAULT_ROOT, _project_snapshots


DEFAULT_SUMMARY_TIMEZONE = "Europe/Sofia"
TASK_STAGE_OPTIONS = {
    option["name"] for option in NotionClient.PROJECT_STAGE_OPTIONS
}


@dataclass(frozen=True)
class DailySummaryResult:
    summary_date: str
    timezone_name: str
    headline: str
    summary_markdown: str
    agent_updates: dict[str, list[str]]
    awaiting_feedback_projects: list[str]
    completed_runs: int
    failed_runs: int
    approvals_processed: int
    posted_to_slack: bool


@dataclass(frozen=True)
class TaskIntakeResult:
    task_id: str
    task_page_url: str
    project_name: str
    title: str
    kind: str
    stage: str
    status: str
    ready_for_run: bool
    workspace_path: str


@dataclass(frozen=True)
class _ProjectTarget:
    display_name: str
    page_id: str
    workspace_path: str


def _notion_url(notion_id: str) -> str:
    return f"https://www.notion.so/{notion_id.replace('-', '')}"


def _normalize_project_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def _chunk_text(value: str, limit: int = 1600) -> list[str]:
    normalized = value.strip()
    if not normalized:
        return []
    paragraphs = [item.strip() for item in normalized.splitlines() if item.strip()]
    if not paragraphs:
        paragraphs = [normalized]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        if not current:
            current = paragraph
            continue
        candidate = f"{current}\n\n{paragraph}"
        if len(candidate) <= limit:
            current = candidate
            continue
        chunks.append(current)
        if len(paragraph) <= limit:
            current = paragraph
            continue
        start = 0
        while start < len(paragraph):
            end = min(start + limit, len(paragraph))
            chunks.append(paragraph[start:end])
            start = end
        current = ""
    if current:
        chunks.append(current)
    return chunks


def _paragraph_block(text: str) -> dict[str, object]:
    return {
        "object": "block",
        "type": "paragraph",
        "paragraph": {"rich_text": [NotionClient._text(text)]},
    }


def _heading_block(level: int, text: str) -> dict[str, object]:
    block_type = f"heading_{level}"
    return {
        "object": "block",
        "type": block_type,
        block_type: {"rich_text": [NotionClient._text(text)]},
    }


def _callout_block(text: str, emoji: str) -> dict[str, object]:
    return {
        "object": "block",
        "type": "callout",
        "callout": {
            "rich_text": [NotionClient._text(text)],
            "icon": {"type": "emoji", "emoji": emoji},
        },
    }


def _short_text(value: str, limit: int = 1800) -> str:
    compact = " ".join(value.split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 3] + "..."


def _summary_date(target_date: date | None, timezone_name: str) -> date:
    if target_date is not None:
        return target_date
    timezone = ZoneInfo(timezone_name)
    return datetime.now(timezone).date() - timedelta(days=1)


def _agent_sections_template() -> dict[str, list[str]]:
    return {
        "Planner": [],
        "Builder": [],
        "Tester / Auditor": [],
        "Memory": [],
        "Human Approvals": [],
    }


def _task_title_for_event(run: RunRecord | None, fallback: str) -> str:
    if run is None:
        return fallback
    return run.task_payload.title or fallback


def _append_unique(target: list[str], value: str) -> None:
    if value not in target:
        target.append(value)


def _summarize_event(
    event: RunEvent,
    runs_by_id: dict[str, RunRecord],
    sections: dict[str, list[str]],
) -> None:
    run = runs_by_id.get(event.run_id)
    task_title = _task_title_for_event(run, event.run_id)
    payload: dict[str, object]
    try:
        payload = json.loads(event.payload)
    except json.JSONDecodeError:
        payload = {}

    if event.event_type == "run_created":
        _append_unique(sections["Planner"], f"Opened `{task_title}`.")
        return
    if event.event_type == "state_transition":
        agent = str(payload.get("agent", ""))
        summary = str(payload.get("summary", "")).strip() or "Updated the run."
        if agent == "planner":
            _append_unique(sections["Planner"], f"Planned `{task_title}` -> {summary}")
        elif agent == "builder":
            _append_unique(sections["Builder"], f"Worked on `{task_title}` -> {summary}")
        elif agent == "qa":
            _append_unique(sections["Tester / Auditor"], f"Audited `{task_title}` -> {summary}")
        elif agent == "memory":
            _append_unique(sections["Memory"], f"Captured learnings for `{task_title}` -> {summary}")
        return
    if event.event_type == "approval_created":
        _append_unique(sections["Human Approvals"], f"Requested approval for `{task_title}`.")
        return
    if event.event_type == "approval_decided":
        status = str(payload.get("status", "updated")).replace("_", " ")
        _append_unique(sections["Human Approvals"], f"{status.title()} `{task_title}`.")
        return
    if event.event_type == "memory_written":
        _append_unique(sections["Memory"], f"Stored memory from `{task_title}`.")


def _render_daily_summary_markdown(
    *,
    headline: str,
    summary_date: date,
    agent_updates: dict[str, list[str]],
    awaiting_feedback_projects: list[str],
    completed_runs: int,
    failed_runs: int,
    approvals_processed: int,
) -> str:
    lines = [
        f"# {headline}",
        "",
        f"Date covered: {summary_date.isoformat()}",
        "",
        "## Overview",
        "",
        f"- Completed runs: `{completed_runs}`",
        f"- Failed runs: `{failed_runs}`",
        f"- Approvals processed: `{approvals_processed}`",
        f"- Projects awaiting feedback: `{', '.join(awaiting_feedback_projects) if awaiting_feedback_projects else 'None'}`",
        "",
    ]
    for section, updates in agent_updates.items():
        lines.extend([f"## {section}", ""])
        if updates:
            lines.extend([f"- {item}" for item in updates])
        else:
            lines.append("- No recorded activity.")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def _summary_slack_blocks(
    headline: str,
    summary_date: date,
    agent_updates: dict[str, list[str]],
    awaiting_feedback_projects: list[str],
    completed_runs: int,
    failed_runs: int,
    approvals_processed: int,
) -> list[dict[str, object]]:
    blocks: list[dict[str, object]] = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": headline},
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Date covered*\n{summary_date.isoformat()}"},
                {"type": "mrkdwn", "text": f"*Approvals processed*\n{approvals_processed}"},
                {"type": "mrkdwn", "text": f"*Completed runs*\n{completed_runs}"},
                {"type": "mrkdwn", "text": f"*Failed runs*\n{failed_runs}"},
            ],
        },
    ]
    waiting_text = ", ".join(awaiting_feedback_projects) if awaiting_feedback_projects else "None"
    blocks.append(
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Projects awaiting feedback*\n{waiting_text}",
            },
        }
    )
    for section, updates in agent_updates.items():
        text = "\n".join(f"• {item}" for item in updates) if updates else "• No recorded activity."
        blocks.append(
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*{section}*\n{text}"},
            }
        )
    return blocks


def generate_daily_summary(
    settings: Settings,
    *,
    target_date: date | None = None,
    timezone_name: str = DEFAULT_SUMMARY_TIMEZONE,
    post_to_slack: bool = False,
) -> DailySummaryResult:
    summary_date = _summary_date(target_date, timezone_name)
    timezone = ZoneInfo(timezone_name)

    store = RuntimeStore(settings.database_path)
    store.initialize()
    runs = store.list_runs(limit=200)
    runs_by_id = {run.run_id: run for run in runs}
    all_events = store.list_recent_events(limit=400)
    events = sorted(
        [
            event
            for event in all_events
            if event.created_at.astimezone(timezone).date() == summary_date
        ],
        key=lambda item: item.created_at,
    )
    approvals = [
        approval
        for approval in store.list_approval_requests(limit=100)
        if approval.decided_at is not None
        and approval.decided_at.astimezone(timezone).date() == summary_date
    ]
    agent_updates = _agent_sections_template()
    for event in events:
        _summarize_event(event, runs_by_id, agent_updates)

    completed_runs = len(
        [
            run
            for run in runs
            if run.finished_at is not None
            and run.finished_at.astimezone(timezone).date() == summary_date
            and run.state.value == "completed"
        ]
    )
    failed_runs = len(
        [
            run
            for run in runs
            if run.finished_at is not None
            and run.finished_at.astimezone(timezone).date() == summary_date
            and run.state.value == "failed"
        ]
    )
    try:
        snapshots = _project_snapshots(DEFAULT_ROOT, datetime.now(timezone).strftime("%Y-%m-%d"))
    except Exception:
        snapshots = []
    awaiting_feedback_projects = [
        snapshot.display_name for snapshot in snapshots if snapshot.awaiting_feedback
    ]
    headline = f"EryzeOS daily summary for {summary_date.isoformat()}"
    markdown = _render_daily_summary_markdown(
        headline=headline,
        summary_date=summary_date,
        agent_updates=agent_updates,
        awaiting_feedback_projects=awaiting_feedback_projects,
        completed_runs=completed_runs,
        failed_runs=failed_runs,
        approvals_processed=len(approvals),
    )

    posted = False
    if post_to_slack and settings.slack_webhook_url:
        notifier = SlackClient(settings.slack_webhook_url)
        try:
            notifier.notify(
                text=headline,
                blocks=_summary_slack_blocks(
                    headline=headline,
                    summary_date=summary_date,
                    agent_updates=agent_updates,
                    awaiting_feedback_projects=awaiting_feedback_projects,
                    completed_runs=completed_runs,
                    failed_runs=failed_runs,
                    approvals_processed=len(approvals),
                ),
            )
            posted = True
        finally:
            notifier.close()

    return DailySummaryResult(
        summary_date=summary_date.isoformat(),
        timezone_name=timezone_name,
        headline=headline,
        summary_markdown=markdown,
        agent_updates=agent_updates,
        awaiting_feedback_projects=awaiting_feedback_projects,
        completed_runs=completed_runs,
        failed_runs=failed_runs,
        approvals_processed=len(approvals),
        posted_to_slack=posted,
    )


def _project_targets(settings: Settings, store: RuntimeStore) -> dict[str, _ProjectTarget]:
    sync_marker = datetime.now(ZoneInfo(DEFAULT_SUMMARY_TIMEZONE)).strftime("%Y-%m-%d")
    targets: dict[str, _ProjectTarget] = {}
    local_targets: dict[str, _ProjectTarget] = {}

    demo_project = store.get_notion_resource("page:project:demo")
    if demo_project is not None:
        target = _ProjectTarget(
            display_name="Eryze HQ Operating System",
            page_id=demo_project.notion_id,
            workspace_path=str(DEFAULT_ROOT / "eryze-os"),
        )
        for alias in {"eryzehq", "eryzeos", "eryzehqoperatingsystem", "hq", "eryze"}:
            targets[alias] = target

    try:
        snapshots = _project_snapshots(DEFAULT_ROOT, sync_marker)
    except Exception:
        snapshots = []
    for snapshot in snapshots:
        project_entry = store.get_notion_resource(f"page:project:{snapshot.slug}")
        if project_entry is None:
            continue
        target = _ProjectTarget(
            display_name=snapshot.display_name,
            page_id=project_entry.notion_id,
            workspace_path=str(snapshot.repo_path),
        )
        aliases = {
            _normalize_project_key(snapshot.slug),
            _normalize_project_key(snapshot.display_name),
        }
        for alias in aliases:
            local_targets[alias] = target

    projects_db = store.get_notion_resource("database:projects")
    if projects_db is not None and settings.notion_token:
        notion = NotionClient(
            token=settings.notion_token,
            notion_version=settings.notion_version,
            parent_page_id=settings.notion_parent_page_id,
        )
        try:
            pages = notion.query_database_pages(
                projects_db.notion_id,
                sorts=[{"property": "Name", "direction": "ascending"}],
            )
            for page in pages:
                properties = page.get("properties", {})
                if not isinstance(properties, dict):
                    continue
                name = NotionClient._title_value(properties, "Name")
                page_id = str(page.get("id", ""))
                normalized = _normalize_project_key(name)
                local_target = local_targets.get(normalized)
                target = _ProjectTarget(
                    display_name=name,
                    page_id=page_id,
                    workspace_path=(
                        local_target.workspace_path
                        if local_target is not None
                        else str(settings.demo_workspace_path)
                    ),
                )
                targets[normalized] = target
        finally:
            notion.close()
    else:
        targets.update(local_targets)
    return targets


def _default_stage(kind: str) -> str:
    if kind == "customer_feedback":
        return "Testing"
    if kind == "feature_request":
        return "Design"
    return "Proposal"


def _default_title(project_name: str, kind: str) -> str:
    if kind == "customer_feedback":
        return f"{project_name}: address customer feedback"
    if kind == "feature_request":
        return f"{project_name}: scope and implement new feature"
    return f"{project_name}: operator intake"


def _acceptance_criteria(kind: str) -> list[str]:
    if kind == "customer_feedback":
        return [
            "Customer notes are captured clearly",
            "The affected issue is fixed or scoped into a concrete plan",
            "A reviewable follow-up is ready",
        ]
    if kind == "feature_request":
        return [
            "Feature intent is captured clearly",
            "Implementation scope is defined",
            "Acceptance criteria are ready for execution",
        ]
    return [
        "The request is captured clearly",
        "The next action is obvious",
        "The task can be picked up without re-explaining the context",
    ]


def _intake_blocks(
    *,
    kind: str,
    project_name: str,
    requested_by: str,
    ready_for_run: bool,
    notes: str,
) -> list[dict[str, object]]:
    blocks: list[dict[str, object]] = [
        _heading_block(1, "Operator Intake"),
        _callout_block(
            (
                f"Captured as `{kind}` for {project_name}. "
                f"{'This task is ready for execution.' if ready_for_run else 'This task is parked for review and scoping first.'}"
            ),
            "📝",
        ),
        _paragraph_block(f"Requested by: {requested_by}"),
        _heading_block(2, "Raw Notes"),
    ]
    blocks.extend(_paragraph_block(chunk) for chunk in _chunk_text(notes))
    return blocks


def create_task_intake(
    settings: Settings,
    *,
    project: str,
    kind: str,
    notes: str,
    title: str | None = None,
    requested_by: str = "Anastasia",
    ready_for_run: bool = False,
    stage: str | None = None,
) -> TaskIntakeResult:
    store = RuntimeStore(settings.database_path)
    store.initialize()
    notion = NotionClient(
        token=settings.notion_token,
        notion_version=settings.notion_version,
        parent_page_id=settings.notion_parent_page_id,
    )
    try:
        projects_db = store.get_notion_resource("database:projects")
        tasks_db = store.get_notion_resource("database:tasks")
        if projects_db is None or tasks_db is None:
            raise RuntimeError("Notion must be bootstrapped before using task intake.")
        notion.ensure_projects_schema(projects_db.notion_id)
        notion.ensure_tasks_schema(tasks_db.notion_id, projects_db.notion_id)

        targets = _project_targets(settings, store)
        project_key = _normalize_project_key(project)
        target = targets.get(project_key)
        if target is None:
            raise ValueError(f"Unknown project '{project}'. Use Eryze HQ, Pautalia, Livrea, or KidsGo World.")

        resolved_stage = stage or _default_stage(kind)
        if resolved_stage not in TASK_STAGE_OPTIONS:
            raise ValueError(f"Unsupported stage '{resolved_stage}'.")

        created_at = datetime.now(ZoneInfo(DEFAULT_SUMMARY_TIMEZONE)).date()
        next_review = created_at if ready_for_run else created_at + timedelta(days=1)
        resolved_title = title or _default_title(target.display_name, kind)
        approval_policy = "Patch Apply" if kind in {"customer_feedback", "feature_request"} else "Manual"
        task_type = "Build" if kind == "feature_request" else "Ops"
        properties = {
            "Title": {"title": [NotionClient._text(resolved_title)]},
            "Project ID": {"rich_text": [NotionClient._text(target.page_id)]},
            "Project": {"relation": [{"id": target.page_id}]},
            "Status": {"status": {"name": "Not started"}},
            "Ready for Run": {"checkbox": ready_for_run},
            "Stage": {"select": {"name": resolved_stage}},
            "Blocked": {"checkbox": False},
            "Awaiting Feedback": {"checkbox": False},
            "Owner": {"rich_text": [NotionClient._text(requested_by)]},
            "Next Review": {"date": {"start": next_review.isoformat()}},
            "Goal": {"rich_text": [NotionClient._text(_short_text(notes))]},
            "Type": {"select": {"name": task_type}},
            "Constraints": {
                "rich_text": [
                    NotionClient._text(
                        "\n".join(
                            [
                                f"intake_kind={kind}",
                                f"requested_by={requested_by}",
                                f"captured_on={created_at.isoformat()}",
                            ]
                        )
                    )
                ]
            },
            "Acceptance Criteria": {
                "rich_text": [NotionClient._text("\n".join(_acceptance_criteria(kind)))]
            },
            "Workspace Path": {"rich_text": [NotionClient._text(target.workspace_path)]},
            "Approval Policy": {"select": {"name": approval_policy}},
        }
        task_id = notion.create_page(tasks_db.notion_id, properties)
        notion.append_children(
            task_id,
            _intake_blocks(
                kind=kind,
                project_name=target.display_name,
                requested_by=requested_by,
                ready_for_run=ready_for_run,
                notes=notes,
            ),
        )
        store.register_notion_resource(
            f"page:task:intake:{task_id}",
            "task",
            task_id,
            metadata={"kind": kind, "project": target.display_name},
        )
        return TaskIntakeResult(
            task_id=task_id,
            task_page_url=_notion_url(task_id),
            project_name=target.display_name,
            title=resolved_title,
            kind=kind,
            stage=resolved_stage,
            status="Not started",
            ready_for_run=ready_for_run,
            workspace_path=target.workspace_path,
        )
    finally:
        notion.close()
