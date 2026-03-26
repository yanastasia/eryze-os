from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Optional

from eryze_os.config import Settings
from eryze_os.integrations.notion import NotionClient
from eryze_os.runtime.models import ApprovalRequest, RunEvent, RunRecord
from eryze_os.runtime.store import RuntimeStore, utc_now
from eryze_os.services.external_projects import DEFAULT_ROOT, _project_snapshots
from eryze_os.services.operator_tools import DEFAULT_SUMMARY_TIMEZONE, generate_daily_summary


@dataclass(frozen=True)
class MissionHealth:
    app_name: str
    startup_error: Optional[str]
    runtime_database: str
    runtime_store_ready: bool
    notion_connected: bool
    notion_error: Optional[str]


@dataclass(frozen=True)
class MissionStats:
    active_runs: int
    pending_approvals: int
    ready_tasks: int
    blocked_tasks: int
    awaiting_feedback_projects: int


@dataclass(frozen=True)
class MissionProject:
    page_id: str
    page_url: str
    name: str
    status: str
    stage: str
    awaiting_feedback: bool
    objective: str


@dataclass(frozen=True)
class MissionTask:
    page_id: str
    page_url: str
    title: str
    project_name: str
    status: str
    stage: str
    ready_for_run: bool
    blocked: bool
    awaiting_feedback: bool
    owner: str
    next_review: Optional[str]


@dataclass(frozen=True)
class MissionRun:
    run_id: str
    task_title: str
    state: str
    agent: str
    model: str
    started_at: str
    finished_at: Optional[str]
    summary: str


@dataclass(frozen=True)
class MissionApproval:
    approval_id: str
    run_id: str
    status: str
    action_type: str
    requested_at: str
    decided_at: Optional[str]
    target_workspace: str


@dataclass(frozen=True)
class MissionEvent:
    created_at: str
    run_id: str
    task_title: str
    agent: str
    event_type: str
    summary: str


@dataclass(frozen=True)
class MissionExternalProject:
    name: str
    slug: str
    priority: str
    stage: str
    awaiting_feedback: bool
    summary: str
    blocker: str
    next_action: str


@dataclass(frozen=True)
class MissionDailySummary:
    summary_date: str
    headline: str
    summary_markdown: str
    agent_updates: dict[str, list[str]]
    awaiting_feedback_projects: list[str]


@dataclass(frozen=True)
class MissionControlSnapshot:
    generated_at: str
    health: MissionHealth
    stats: MissionStats
    projects: list[MissionProject]
    tasks: list[MissionTask]
    runs: list[MissionRun]
    approvals: list[MissionApproval]
    recent_events: list[MissionEvent]
    external_projects: list[MissionExternalProject]
    daily_summary: MissionDailySummary
    links: dict[str, str]


def _notion_url(notion_id: str) -> str:
    return f"https://www.notion.so/{notion_id.replace('-', '')}"


def _event_summary(event: RunEvent, run_lookup: dict[str, RunRecord]) -> tuple[str, str]:
    run = run_lookup.get(event.run_id)
    task_title = run.task_payload.title if run is not None else event.run_id
    agent = "system"
    summary = event.event_type.replace("_", " ")
    try:
        payload = json.loads(event.payload)
    except json.JSONDecodeError:
        payload = {}
    if event.event_type == "run_created":
        agent = "planner"
        summary = "Run queued"
    elif event.event_type == "state_transition":
        agent = str(payload.get("agent", "system"))
        summary = str(payload.get("summary", summary))
    elif event.event_type == "approval_created":
        agent = "human gate"
        summary = "Approval requested"
    elif event.event_type == "approval_decided":
        agent = "human gate"
        summary = f"Approval {payload.get('status', 'updated')}"
    elif event.event_type == "memory_written":
        agent = "memory"
        summary = "Memory written"
    return task_title, f"{agent}|{summary}"


def _run_rows(runs: list[RunRecord]) -> list[MissionRun]:
    return [
        MissionRun(
            run_id=run.run_id,
            task_title=run.task_payload.title,
            state=run.state.value,
            agent=run.agent,
            model=run.model,
            started_at=run.started_at.isoformat(),
            finished_at=run.finished_at.isoformat() if run.finished_at is not None else None,
            summary=run.summary,
        )
        for run in runs
    ]


def _approval_rows(approvals: list[ApprovalRequest]) -> list[MissionApproval]:
    return [
        MissionApproval(
            approval_id=approval.approval_id,
            run_id=approval.run_id,
            status=approval.status.value,
            action_type=approval.action_type,
            requested_at=approval.requested_at.isoformat(),
            decided_at=approval.decided_at.isoformat() if approval.decided_at is not None else None,
            target_workspace=approval.target_workspace,
        )
        for approval in approvals
    ]


def _external_rows(settings: Settings) -> list[MissionExternalProject]:
    try:
        sync_marker = utc_now().strftime("%Y-%m-%d")
        snapshots = _project_snapshots(DEFAULT_ROOT, sync_marker)
    except Exception:
        return []
    return [
        MissionExternalProject(
            name=snapshot.display_name,
            slug=snapshot.slug,
            priority=snapshot.priority_label,
            stage=snapshot.stage_label,
            awaiting_feedback=snapshot.awaiting_feedback,
            summary=snapshot.priority_summary,
            blocker=snapshot.blockers[0] if snapshot.blockers else "",
            next_action=snapshot.next_actions[0] if snapshot.next_actions else "",
        )
        for snapshot in snapshots
    ]


def build_mission_control_snapshot(settings: Settings) -> MissionControlSnapshot:
    store = RuntimeStore(settings.database_path)
    store.initialize()

    runs = store.list_runs(limit=24)
    approvals = store.list_approval_requests(limit=24)
    recent_events = store.list_recent_events(limit=30)
    run_lookup = {run.run_id: run for run in runs}

    projects: list[MissionProject] = []
    tasks: list[MissionTask] = []
    links: dict[str, str] = {}
    notion_connected = False
    notion_error: Optional[str] = None

    projects_db = store.get_notion_resource("database:projects")
    tasks_db = store.get_notion_resource("database:tasks")
    hq_root = store.get_notion_resource("page:hq:root")
    studio_dashboard = store.get_notion_resource("page:dashboard:studio")
    if projects_db is not None:
        links["projects_database"] = _notion_url(projects_db.notion_id)
    if tasks_db is not None:
        links["tasks_database"] = _notion_url(tasks_db.notion_id)
    if hq_root is not None:
        links["hq_root"] = _notion_url(hq_root.notion_id)
    if studio_dashboard is not None:
        links["notion_studio_dashboard"] = _notion_url(studio_dashboard.notion_id)

    if settings.notion_token and projects_db is not None and tasks_db is not None:
        notion = NotionClient(
            token=settings.notion_token,
            notion_version=settings.notion_version,
            parent_page_id=settings.notion_parent_page_id,
        )
        try:
            project_pages = notion.query_database_pages(
                projects_db.notion_id,
                sorts=[{"property": "Name", "direction": "ascending"}],
            )
            project_lookup: dict[str, str] = {}
            for page in project_pages:
                properties = page.get("properties", {})
                if not isinstance(properties, dict):
                    continue
                page_id = str(page.get("id", ""))
                name = NotionClient._title_value(properties, "Name")
                project_lookup[page_id] = name
                projects.append(
                    MissionProject(
                        page_id=page_id,
                        page_url=str(page.get("url", _notion_url(page_id))),
                        name=name,
                        status=NotionClient._status_value(properties, "Status") or "",
                        stage=NotionClient._select_value(properties, "Stage") or "",
                        awaiting_feedback=NotionClient._checkbox_value(properties, "Awaiting Feedback"),
                        objective=NotionClient._rich_text_value(properties, "Objective"),
                    )
                )

            task_pages = notion.query_database_pages(
                tasks_db.notion_id,
                sorts=[{"timestamp": "last_edited_time", "direction": "descending"}],
            )
            for page in task_pages:
                properties = page.get("properties", {})
                if not isinstance(properties, dict):
                    continue
                page_id = str(page.get("id", ""))
                relation_ids = NotionClient._relation_ids(properties, "Project")
                related_project = project_lookup.get(relation_ids[0], "") if relation_ids else ""
                tasks.append(
                    MissionTask(
                        page_id=page_id,
                        page_url=str(page.get("url", _notion_url(page_id))),
                        title=NotionClient._title_value(properties, "Title"),
                        project_name=related_project,
                        status=NotionClient._status_value(properties, "Status") or "",
                        stage=NotionClient._select_value(properties, "Stage") or "",
                        ready_for_run=NotionClient._checkbox_value(properties, "Ready for Run"),
                        blocked=NotionClient._checkbox_value(properties, "Blocked"),
                        awaiting_feedback=NotionClient._checkbox_value(properties, "Awaiting Feedback"),
                        owner=NotionClient._rich_text_value(properties, "Owner"),
                        next_review=NotionClient._date_start_value(properties, "Next Review"),
                    )
                )
            notion_connected = True
        except Exception as exc:
            notion_error = str(exc)
        finally:
            notion.close()

    stats = MissionStats(
        active_runs=len([run for run in runs if run.state.value not in {"completed", "failed"}]),
        pending_approvals=len([approval for approval in approvals if approval.status.value == "pending"]),
        ready_tasks=len([task for task in tasks if task.status == "Not started" and task.ready_for_run]),
        blocked_tasks=len([task for task in tasks if task.blocked]),
        awaiting_feedback_projects=len([project for project in projects if project.awaiting_feedback]),
    )
    try:
        summary = generate_daily_summary(
            settings,
            timezone_name=DEFAULT_SUMMARY_TIMEZONE,
            post_to_slack=False,
        )
    except Exception:
        summary = None
    recent_event_rows: list[MissionEvent] = []
    for event in recent_events:
        task_title, encoded = _event_summary(event, run_lookup)
        agent, _, summary_text = encoded.partition("|")
        recent_event_rows.append(
            MissionEvent(
                created_at=event.created_at.isoformat(),
                run_id=event.run_id,
                task_title=task_title,
                agent=agent,
                event_type=event.event_type,
                summary=summary_text,
            )
        )

    return MissionControlSnapshot(
        generated_at=utc_now().isoformat(),
        health=MissionHealth(
            app_name=settings.app_name,
            startup_error="; ".join(settings.startup_issues()) if settings.startup_issues() else None,
            runtime_database=str(settings.database_path),
            runtime_store_ready=store.is_initialized(),
            notion_connected=notion_connected,
            notion_error=notion_error,
        ),
        stats=stats,
        projects=projects,
        tasks=tasks,
        runs=_run_rows(runs),
        approvals=_approval_rows(approvals),
        recent_events=recent_event_rows,
        external_projects=_external_rows(settings),
        daily_summary=MissionDailySummary(
            summary_date=summary.summary_date if summary is not None else "",
            headline=summary.headline if summary is not None else "Daily summary unavailable",
            summary_markdown=(
                summary.summary_markdown
                if summary is not None
                else "Daily summary is unavailable in this environment."
            ),
            agent_updates=summary.agent_updates if summary is not None else {},
            awaiting_feedback_projects=(
                summary.awaiting_feedback_projects if summary is not None else []
            ),
        ),
        links=links,
    )
