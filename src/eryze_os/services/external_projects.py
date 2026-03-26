from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from eryze_os.config import Settings
from eryze_os.integrations.notion import NotionClient
from eryze_os.runtime.models import (
    ApprovalRequest,
    ApprovalStatus,
    DecisionRecord,
    MemoryItem,
    NotionRegistryEntry,
    RunEvent,
    RunRecord,
    RunState,
)
from eryze_os.runtime.store import RuntimeStore, utc_now


DEFAULT_ROOT = Path("/Users/anastasia/Projects/Github")
DEFAULT_DOC_PATH = Path("/Users/anastasia/Projects/Github/eryze-os/docs/external-projects-status.md")


@dataclass(frozen=True)
class ProjectSnapshot:
    slug: str
    display_name: str
    repo_path: Path
    remote_url: str
    branch: str
    status_label: str
    stage_label: str
    awaiting_feedback: bool
    priority_label: str
    priority_rank: int
    priority_summary: str
    objective: str
    summary: str
    stack: list[str]
    repo_state: list[str]
    risks: list[str]
    blockers: list[str]
    next_actions: list[str]
    task_title: str
    task_goal: str
    task_constraints: list[str]
    task_acceptance: list[str]
    memory_title: str
    memory_content: str
    decision_title: str
    decision_reason: str
    decision_impact: str


@dataclass(frozen=True)
class ExternalProjectSyncResult:
    sync_marker: str
    doc_path: str
    synced_projects: list[str]
    project_pages: dict[str, str]
    task_pages: dict[str, str]
    memory_pages: dict[str, str]
    decision_pages: dict[str, str]
    dashboard_pages: dict[str, str]


@dataclass(frozen=True)
class HqPageSyncResult:
    sync_marker: str
    hq_page_url: str
    eryze_os_page_url: str
    linked_pages: dict[str, str]


TableCell = tuple[str, Optional[str]]


def _run(command: list[str], cwd: Path) -> str:
    result = subprocess.run(
        command,
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _run_optional(command: list[str], cwd: Path, fallback: str) -> str:
    result = subprocess.run(
        command,
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return fallback
    output = result.stdout.strip()
    return output or fallback


def _repo_dirty_lines(path: Path) -> list[str]:
    output = _run(["git", "status", "--short"], path)
    return [line for line in output.splitlines() if line.strip()]


def _project_snapshots(root: Path, sync_marker: str) -> list[ProjectSnapshot]:
    pautalia_path = root / "pautalia"
    livrea_path = root / "livrea"
    kidsgo_world_path = root / "KidsGo" / "kidsgo-world"

    pautalia_dirty = _repo_dirty_lines(pautalia_path)
    livrea_dirty = _repo_dirty_lines(livrea_path)
    kidsgo_world_dirty = _repo_dirty_lines(kidsgo_world_path)

    return sorted(
        [
        ProjectSnapshot(
            slug="pautalia",
            display_name="Pautalia",
            repo_path=pautalia_path,
            remote_url=_run(["git", "remote", "get-url", "origin"], pautalia_path),
            branch=_run(["git", "branch", "--show-current"], pautalia_path),
            status_label="In progress",
            stage_label="Testing",
            awaiting_feedback=True,
            priority_label="Medium",
            priority_rank=3,
            priority_summary="Validate the production environment and database-backed lead flow before calling Pautalia release-ready, while waiting on client feedback.",
            objective="Keep the residential sales site deployable while static inventory remains the public source and Prisma/PostgreSQL powers leads and analytics.",
            summary="Clean web repo on main. Next.js 15 App Router frontend is in place, API surface is standardized under /api/pautalia/*, and deployment shape is already documented for Render.",
            stack=[
                "Next.js 15 App Router",
                "TypeScript strict mode",
                "Tailwind CSS 4",
                "Prisma 6",
                "PostgreSQL / Supabase-compatible DATABASE_URL",
            ],
            repo_state=[
                f"Branch: {_run(['git', 'branch', '--show-current'], pautalia_path)}",
                "Working tree: clean"
                if not pautalia_dirty
                else f"Working tree: {len(pautalia_dirty)} modified paths",
                "Inventory defaults to static curated data in src/data/site.ts",
                "Render blueprint exists via render.yaml",
            ],
            risks=[
                "Production readiness still depends on validating DATABASE_URL and NEXT_PUBLIC_SITE_URL in the real deploy target.",
                "Lead and analytics flows need end-to-end smoke testing against the database before calling the runtime stable.",
                "The future switch from static to database-backed public inventory should stay explicit, not accidental.",
            ],
            blockers=[
                "The production Render environment has not been fully validated yet.",
                "Lead capture and analytics writes still need a live database smoke test.",
            ],
            next_actions=[
                "Smoke-test POST /api/pautalia/leads and /api/pautalia/events against the target database.",
                "Confirm build and runtime env vars on Render before wider stakeholder review.",
                "Document whether inventory remains static-only for the next release window.",
            ],
            task_title="Pautalia: validate production runtime and lead flow",
            task_goal="Confirm the deploy target, lead capture, and analytics writes are healthy before treating Pautalia as release-ready.",
            task_constraints=[
                f"repo_path={pautalia_path}",
                "inventory_source=static by default",
                "deployment_target=Render",
            ],
            task_acceptance=[
                "Production env vars are confirmed",
                "Lead writes succeed against PostgreSQL",
                "Analytics events are recorded correctly",
            ],
            memory_title=f"Pautalia project snapshot ({sync_marker})",
            memory_content=(
                "Status: in progress.\n"
                "Repo is clean on main and already shaped for deployment. The site is a Next.js 15 App Router application with strict TypeScript, Prisma, and a static inventory default. "
                "The biggest near-term work is deployment validation: confirm env vars, exercise lead capture and analytics writes, keep the static-versus-database inventory boundary explicit, and wait for client feedback before calling the release path settled."
            ),
            decision_title="Keep Pautalia public inventory static until a deliberate sync milestone",
            decision_reason=(
                "The current repo and README explicitly treat static curated catalog data as the public runtime default while Prisma/PostgreSQL handles leads, analytics, and future sync options. "
                "That boundary keeps the deploy surface smaller while production validation is still in progress."
            ),
            decision_impact="Medium",
        ),
        ProjectSnapshot(
            slug="livrea",
            display_name="Livrea",
            repo_path=livrea_path,
            remote_url=_run_optional(
                ["git", "remote", "get-url", "origin"],
                livrea_path,
                "origin not configured",
            ),
            branch=_run(["git", "branch", "--show-current"], livrea_path),
            status_label="In progress",
            stage_label="Development",
            awaiting_feedback=False,
            priority_label="High",
            priority_rank=2,
            priority_summary="Turn the current dirty master snapshot into a reproducible checkpoint and prove the real-device path.",
            objective="Stabilize the Expo mobile app plus Express backend so BOOX import, logging, and deployment can move from prototype into repeatable real-device testing.",
            summary="Active mobile/server product in a heavy in-flight state. The repo is dirty on master, has substantial uncommitted structural changes, and its strongest current source of truth lives in the PRD/backlog/deployment docs rather than a top-level README.",
            stack=[
                "Expo 55 / React Native 0.83",
                "React Navigation",
                "Express 5 backend",
                "better-sqlite3 plus PostgreSQL migration tooling",
                "EAS build + Oracle/Neon deployment docs",
            ],
            repo_state=[
                f"Branch: {_run(['git', 'branch', '--show-current'], livrea_path)}",
                f"Working tree: {len(livrea_dirty)} modified or untracked paths",
                "Docs include lean PRD, founder backlog, and Oracle/Neon/EAS deploy runbook",
                "App surface includes auth, feed, logging, focus, profile, and BOOX sync flows",
            ],
            risks=[
                "The dirty working tree on master makes current state easy to lose or misread until branch hygiene is tightened.",
                "Real-device and BOOX export validation still appears to be an active milestone rather than a completed one.",
                "Setup clarity is weaker than Pautalia because the most useful status lives across docs and code instead of a single root readme.",
            ],
            blockers=[
                "The current master branch is too dirty to treat as a reliable automation baseline.",
                "Real-device API behavior and BOOX flows still need proof in the current build, not just documentation.",
            ],
            next_actions=[
                "Stabilize the current working tree into a named branch or documented checkpoint.",
                "Verify the Expo app against the current API base URL and backend on a real device.",
                "Use the deployment runbook to close the loop on Oracle/Neon/EAS setup and BOOX import fixtures.",
            ],
            task_title="Livrea: stabilize branch state and real-device path",
            task_goal="Turn the current in-flight Livrea state into a reproducible checkpoint for BOOX and phone testing.",
            task_constraints=[
                f"repo_path={livrea_path}",
                "repo_state=dirty master working tree",
                "app_stack=Expo + Express",
            ],
            task_acceptance=[
                "Current branch or checkpoint strategy is documented",
                "Real-device API connectivity is verified",
                "Deployment runbook aligns with the current codebase",
            ],
            memory_title=f"Livrea project snapshot ({sync_marker})",
            memory_content=(
                "Status: in progress.\n"
                "Livrea is a mobile-first reading product built with Expo/React Native and an Express backend. "
                "The repo is currently dirty on master with meaningful structural work in flight, while docs show a clear push toward BOOX testing and Oracle/Neon/EAS deployment. "
                "The immediate need is not new feature breadth; it is turning the current state into a reproducible checkpoint and proving the real-device path."
            ),
            decision_title="Treat Livrea as an in-flight product snapshot until branch hygiene improves",
            decision_reason=(
                "The current repo shows significant uncommitted and newly added paths while the product direction is documented in backlog and deployment notes. "
                "That means EryzeOS should summarize and track Livrea, but avoid assuming the repo is at a stable automation-ready baseline."
            ),
            decision_impact="High",
        ),
        ProjectSnapshot(
            slug="kidsgo-world",
            display_name="KidsGo World",
            repo_path=kidsgo_world_path,
            remote_url=_run(["git", "remote", "get-url", "origin"], kidsgo_world_path),
            branch=_run(["git", "branch", "--show-current"], kidsgo_world_path),
            status_label="In progress",
            stage_label="Development",
            awaiting_feedback=False,
            priority_label="High",
            priority_rank=1,
            priority_summary="Stabilize the manual-first pilot baseline and confirm the Neon-backed operator path before piling on more ingestion work.",
            objective="Keep KidsGo World reliable for the Kumanovo pilot by treating curated manual content and Neon-backed admin flows as the core product while ingestion stays explicitly optional.",
            summary="Pilot-oriented React/Vite app on main with Neon Auth and Neon Data API as the active browser contract. README and pilot architecture are clear, but the repo is in the middle of a large dirty refactor touching admin, ingestion, docs, migrations, and testing setup.",
            stack=[
                "Vite + React",
                "TypeScript strict mode",
                "Tailwind CSS",
                "Neon Auth + Neon Data API",
                "Vitest + pnpm-based local workflow",
            ],
            repo_state=[
                f"Branch: {_run(['git', 'branch', '--show-current'], kidsgo_world_path)}",
                f"Working tree: {len(kidsgo_world_dirty)} modified or untracked paths",
                "README and pilot architecture explicitly default the product to a manual-first curated model",
                "Neon migrations and compatibility shims for dormant Supabase paths are both present on disk",
            ],
            risks=[
                "A large in-flight refactor on main raises the chance that the documented pilot shape and the actual runtime drift apart.",
                "Neon, RLS, admin UX, and ingestion changes appear to be moving together, which can blur the current pilot baseline.",
                "The backlog still flags testing debt and schema work, so operator confidence should come from validation, not just architecture docs.",
            ],
            blockers=[
                "The current main branch is heavily dirty, so there is no clean pilot checkpoint yet.",
                "Pilot readiness still depends on validating Neon environment values and the manual parent, organizer, and admin flows in the current build.",
            ],
            next_actions=[
                "Checkpoint the current main-branch refactor into a clean branch or commit boundary.",
                "Run pnpm typecheck, build, and test in kidsgo-world and fix any regressions before more feature work.",
                "Validate manual-first pilot flows and Neon-backed admin paths with real environment values.",
            ],
            task_title="KidsGo World: stabilize pilot baseline and Neon operator path",
            task_goal="Turn the current KidsGo World refactor into a clean, validated pilot baseline for manual-first operations.",
            task_constraints=[
                f"repo_path={kidsgo_world_path}",
                "pilot_mode=manual-first curated content",
                "data_backend=Neon Auth + Neon Data API",
            ],
            task_acceptance=[
                "A clean checkpoint exists for the current pilot baseline",
                "pnpm typecheck, build, and test status is known and documented",
                "Manual parent, organizer, and admin flows are validated against Neon",
            ],
            memory_title=f"KidsGo World project snapshot ({sync_marker})",
            memory_content=(
                "Status: in progress.\n"
                "KidsGo World is being shaped into a manual-first pilot product where curated provider and activity data remain the source of truth and Neon powers the live browser contract. "
                "The product direction is clearer than the repo hygiene right now: README and pilot docs are explicit, but the main branch is in the middle of a large refactor touching admin, ingestion, migrations, and docs. "
                "The immediate job is to stabilize that baseline and validate the real pilot path before expanding automation again."
            ),
            decision_title="Keep KidsGo World in manual-first pilot mode until the current refactor is stabilized",
            decision_reason=(
                "The README and pilot architecture now explicitly prioritize curated manual provider and activity flows, with ingestion disabled by default and igrame.mk kept as a deliberate staging path. "
                "Holding that line reduces operational risk while the current main-branch refactor and Neon-backed admin path are still being validated."
            ),
            decision_impact="High",
        ),
        ],
        key=lambda snapshot: snapshot.priority_rank,
    )


def _notion_url(notion_id: str) -> str:
    return f"https://www.notion.so/{notion_id.replace('-', '')}"


def _rich_text(content: str, url: Optional[str] = None) -> dict[str, object]:
    text: dict[str, object] = {"content": content[:1900]}
    if url is not None:
        text["link"] = {"url": url}
    return {"type": "text", "text": text}


def _paragraph(text: str, url: Optional[str] = None) -> dict[str, object]:
    return {
        "object": "block",
        "type": "paragraph",
        "paragraph": {"rich_text": [_rich_text(text, url=url)]},
    }


def _heading(level: int, text: str) -> dict[str, object]:
    block_type = f"heading_{level}"
    return {
        "object": "block",
        "type": block_type,
        block_type: {"rich_text": [_rich_text(text)]},
    }


def _bullet(text: str) -> dict[str, object]:
    return {
        "object": "block",
        "type": "bulleted_list_item",
        "bulleted_list_item": {"rich_text": [_rich_text(text)]},
    }


def _callout(text: str, emoji: str) -> dict[str, object]:
    return {
        "object": "block",
        "type": "callout",
        "callout": {
            "rich_text": [_rich_text(text)],
            "icon": {"type": "emoji", "emoji": emoji},
            "color": "gray_background",
        },
    }


def _table_row(cells: list[TableCell]) -> dict[str, object]:
    return {
        "object": "block",
        "type": "table_row",
        "table_row": {
            "cells": [
                [_rich_text(text, url=url)] for text, url in cells
            ]
        },
    }


def _table(headers: list[str], rows: list[list[TableCell]]) -> dict[str, object]:
    return {
        "object": "block",
        "type": "table",
        "table": {
            "table_width": len(headers),
            "has_column_header": True,
            "has_row_header": False,
            "children": [
                _table_row([(header, None) for header in headers]),
                *[_table_row(row) for row in rows],
            ],
        },
    }


def _utc_stamp(value: Optional[datetime]) -> str:
    if value is None:
        return "-"
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _compact(text: str, limit: int = 96) -> str:
    normalized = " ".join(text.split())
    if len(normalized) <= limit:
        return normalized
    return normalized[: limit - 3] + "..."


def _empty_row(width: int, message: str) -> list[TableCell]:
    return [(message, None), *[("", None) for _ in range(width - 1)]]


def _last_change_map(events: list[RunEvent]) -> dict[str, datetime]:
    latest_by_run: dict[str, datetime] = {}
    for event in events:
        if event.run_id not in latest_by_run:
            latest_by_run[event.run_id] = event.created_at
    return latest_by_run


def _recent_change_row(event: RunEvent, runs_by_id: dict[str, RunRecord]) -> list[TableCell]:
    run = runs_by_id.get(event.run_id)
    actor = "system"
    change = event.event_type.replace("_", " ")
    detail = ""
    try:
        payload = json.loads(event.payload)
    except json.JSONDecodeError:
        payload = {}
    if event.event_type == "run_created":
        actor = "planner"
        change = "run created"
        detail = "Run queued"
    elif event.event_type == "state_transition":
        actor = str(payload.get("agent", "system"))
        change = str(payload.get("state", "state change")).replace("_", " ")
        detail = str(payload.get("summary", ""))
    elif event.event_type == "approval_created":
        actor = "human gate"
        change = "approval requested"
        detail = str(payload.get("approval_id", ""))
    elif event.event_type == "approval_decided":
        actor = "human gate"
        change = f"approval {payload.get('status', 'updated')}"
        detail = str(payload.get("approval_id", ""))
    elif event.event_type == "memory_written":
        actor = "memory"
        change = "memory written"
        detail = str(payload.get("memory_id", ""))
    task_title = run.task_payload.title if run is not None else "Unknown task"
    return [
        (_utc_stamp(event.created_at), None),
        (event.run_id, None),
        (_compact(task_title, 40), None),
        (actor, None),
        (change, None),
        (_compact(detail or "-", 60), None),
    ]


def _agent_activity_rows(
    agent: str,
    events: list[RunEvent],
    runs_by_id: dict[str, RunRecord],
    limit: int = 5,
) -> list[list[TableCell]]:
    rows: list[list[TableCell]] = []
    for event in events:
        if event.event_type not in {"run_created", "state_transition"}:
            continue
        try:
            payload = json.loads(event.payload)
        except json.JSONDecodeError:
            continue
        event_agent = "planner" if event.event_type == "run_created" else str(payload.get("agent", ""))
        if event_agent != agent:
            continue
        run = runs_by_id.get(event.run_id)
        task_title = run.task_payload.title if run is not None else "Unknown task"
        state_value = (
            str(payload.get("state", "queued")).replace("_", " ")
            if event.event_type == "state_transition"
            else "queued"
        )
        summary = (
            str(payload.get("summary", "Run queued"))
            if event.event_type == "state_transition"
            else "Run queued"
        )
        rows.append(
            [
                (_utc_stamp(event.created_at), None),
                (event.run_id, None),
                (_compact(task_title, 40), None),
                (state_value, None),
                (_compact(summary, 70), None),
            ]
        )
        if len(rows) >= limit:
            break
    return rows or [_empty_row(5, f"No recent {agent} activity")]


def _active_run_rows(
    runs: list[RunRecord],
    last_change_by_run: dict[str, datetime],
) -> list[list[TableCell]]:
    active_runs = [
        run
        for run in runs
        if run.state not in {RunState.COMPLETED, RunState.FAILED}
    ]
    if not active_runs:
        return [_empty_row(6, "No runs currently in progress")]
    return [
        [
            (_compact(run.task_payload.title, 36), None),
            (run.run_id, None),
            (run.state.value.replace("_", " "), None),
            (run.agent, None),
            (_utc_stamp(last_change_by_run.get(run.run_id, run.started_at)), None),
            (_compact(run.summary, 58), None),
        ]
        for run in active_runs[:6]
    ]


def _approval_rows(approvals: list[ApprovalRequest]) -> list[list[TableCell]]:
    if not approvals:
        return [_empty_row(6, "No approvals yet")]
    pending = [approval for approval in approvals if approval.status == ApprovalStatus.PENDING]
    source = pending or approvals
    return [
        [
            (approval.approval_id, None),
            (approval.run_id, None),
            (approval.status.value, None),
            (approval.action_type, None),
            (_utc_stamp(approval.requested_at), None),
            (_utc_stamp(approval.decided_at), None),
        ]
        for approval in source[:6]
    ]


def _navigation_rows(entries: list[tuple[str, str, str, Optional[str]]]) -> list[list[TableCell]]:
    return [
        [
            (name, None),
            (purpose, None),
            (destination, url),
        ]
        for name, purpose, destination, url in entries
    ]


def _workflow_rows() -> list[list[TableCell]]:
    return [
        [
            ("Intake", None),
            ("Human + Notion", None),
            ("A ready task is claimed exactly once and opened as a run.", None),
            ("One task should map to one active run.", None),
        ],
        [
            ("Plan", None),
            ("Planner", None),
            ("The planner turns the task into an execution brief and checklist.", None),
            ("Prompt and acceptance criteria should be bounded and clear.", None),
        ],
        [
            ("Build", None),
            ("Builder", None),
            ("Codex works in a sandbox and produces a patch, transcript, and file manifest.", None),
            ("Changes stay reviewable and out of the target repo until approval.", None),
        ],
        [
            ("Audit", None),
            ("Tester / Auditor", None),
            ("QA checks allowed paths, acceptance criteria, and review findings before approval.", None),
            ("Failures should stop the run before patch apply.", None),
        ],
        [
            ("Approve", None),
            ("Human", None),
            ("The operator approves or rejects the immutable patch payload.", None),
            ("Digest and approval record should match the intended patch.", None),
        ],
        [
            ("Apply", None),
            ("Builder", None),
            ("Approved patches are applied to the target workspace and the run completes.", None),
            ("Only approved runs should mutate the real workspace.", None),
        ],
        [
            ("Learn", None),
            ("Memory", None),
            ("Summaries and decisions are written back into the OS knowledge base.", None),
            ("Important outcomes should remain queryable later.", None),
        ],
    ]


def _memory_rows(items: list[MemoryItem]) -> list[list[TableCell]]:
    if not items:
        return [_empty_row(4, "No memory items yet")]
    recent_items = list(reversed(items))[:6]
    return [
        [
            (_compact(item.title, 36), None),
            (item.source_run, None),
            (_utc_stamp(item.review_date), None),
            (_compact(item.content, 72), None),
        ]
        for item in recent_items
    ]


def _completed_run_rows(runs: list[RunRecord]) -> list[list[TableCell]]:
    completed_runs = [
        run for run in runs if run.state == RunState.COMPLETED
    ][:6]
    if not completed_runs:
        return [_empty_row(4, "No completed runs yet")]
    return [
        [
            (run.run_id, None),
            (_compact(run.task_payload.title, 40), None),
            (_utc_stamp(run.finished_at), None),
            (_compact(run.summary, 72), None),
        ]
        for run in completed_runs
    ]


def _agent_snapshot_rows(
    planner_rows: list[list[TableCell]],
    builder_rows: list[list[TableCell]],
    tester_rows: list[list[TableCell]],
    memory_rows: list[list[TableCell]],
    links: dict[str, str],
) -> list[list[TableCell]]:
    def summarize(rows: list[list[TableCell]]) -> tuple[str, str]:
        first = rows[0]
        if first[0][0].startswith("No recent "):
            return ("No recent activity", "-")
        return (first[4][0], first[0][0])

    planner_summary, planner_when = summarize(planner_rows)
    builder_summary, builder_when = summarize(builder_rows)
    tester_summary, tester_when = summarize(tester_rows)
    memory_summary, memory_when = summarize(memory_rows)
    return [
        [
            ("Planner", None),
            (_compact(planner_summary, 72), None),
            (planner_when, None),
            ("Open", links["planner_hub"]),
        ],
        [
            ("Builder", None),
            (_compact(builder_summary, 72), None),
            (builder_when, None),
            ("Open", links["builder_hub"]),
        ],
        [
            ("Tester / Auditor", None),
            (_compact(tester_summary, 72), None),
            (tester_when, None),
            ("Open", links["tester_auditor_hub"]),
        ],
        [
            ("Memory", None),
            (_compact(memory_summary, 72), None),
            (memory_when, None),
            ("Open", links["memory_hub"]),
        ],
    ]


def _hq_external_focus_rows(
    snapshots: list[ProjectSnapshot],
    page_links: dict[str, dict[str, str]],
) -> list[list[TableCell]]:
    return [
        [
            (snapshot.display_name, page_links[snapshot.slug]["project"]),
            (snapshot.priority_label, None),
            (_compact(snapshot.priority_summary, 72), None),
            (_compact(snapshot.blockers[0], 72), None),
            ("Status task", page_links[snapshot.slug]["task"]),
        ]
        for snapshot in snapshots[:5]
    ]


def _agent_reference_rows(entries: list[tuple[str, Optional[str]]]) -> list[list[TableCell]]:
    return [
        [
            (name, None),
            ("Open", url),
        ]
        for name, url in entries
    ]


def _agent_hub_children(
    *,
    title: str,
    emoji: str,
    overview: str,
    role_summary: str,
    recent_rows: list[list[TableCell]],
    outputs: list[str],
    operator_checks: list[str],
    reference_rows: list[list[TableCell]],
    extra_sections: Optional[list[dict[str, object]]] = None,
) -> list[dict[str, object]]:
    children: list[dict[str, object]] = [
        _heading(1, f"{emoji} {title}"),
        _callout(role_summary, emoji),
        _paragraph(overview),
        _heading(2, "Recent Activity"),
        _table(
            ["When", "Run", "Task", "State", "Summary"],
            recent_rows,
        ),
        _heading(2, "Core Outputs"),
        *[_bullet(item) for item in outputs],
        _heading(2, "Operator Checks"),
        *[_bullet(item) for item in operator_checks],
    ]
    if extra_sections:
        children.extend(extra_sections)
    children.extend(
        [
            _heading(2, "Reference Links"),
            _table(["Resource", "Link"], reference_rows),
        ]
    )
    return children


def _find_workspace_page(notion: NotionClient, title: str) -> Optional[str]:
    response = notion._client.post(
        "/search",
        json={
            "query": title,
            "filter": {"value": "page", "property": "object"},
        },
    )
    response.raise_for_status()
    for result in response.json().get("results", []):
        parent = result.get("parent", {})
        if parent.get("type") != "page_id":
            continue
        if str(parent.get("page_id", "")).replace("-", "") != notion.parent_page_id:
            continue
        properties = result.get("properties", {})
        title_property = properties.get("title")
        if not title_property:
            continue
        title_items = title_property.get("title", [])
        plain = "".join(str(item.get("plain_text", "")) for item in title_items)
        if plain == title:
            return str(result["id"])
    return None


def _find_child_page(notion: NotionClient, parent_page_id: str, title: str) -> Optional[str]:
    response = notion._client.get(f"/blocks/{parent_page_id}/children")
    response.raise_for_status()
    for block in response.json().get("results", []):
        if block.get("type") != "child_page":
            continue
        child_page = block.get("child_page", {})
        if str(child_page.get("title", "")).strip() != title:
            continue
        return str(block["id"])
    return None


def _list_block_children(notion: NotionClient, block_id: str) -> list[dict[str, object]]:
    response = notion._client.get(f"/blocks/{block_id}/children")
    response.raise_for_status()
    return list(response.json().get("results", []))


def _archive_block(notion: NotionClient, block_id: str) -> None:
    response = notion._client.patch(f"/blocks/{block_id}", json={"archived": True})
    response.raise_for_status()


def _update_page_title(notion: NotionClient, page_id: str, title: str) -> None:
    response = notion._client.patch(
        f"/pages/{page_id}",
        json={"properties": {"title": {"title": [notion._text(title)]}}},
    )
    response.raise_for_status()


def _move_page(notion: NotionClient, page_id: str, parent_page_id: str) -> None:
    response = notion._client.post(
        f"/pages/{page_id}/move",
        json={
            "parent": {
                "type": "page_id",
                "page_id": parent_page_id,
            }
        },
        headers={"Notion-Version": "2026-03-11"},
    )
    response.raise_for_status()


def _append_children_after(
    notion: NotionClient,
    parent_block_id: str,
    children: list[dict[str, object]],
    *,
    after: Optional[str] = None,
) -> None:
    anchor = after
    for chunk in _chunk_children(children):
        payload: dict[str, object] = {"children": chunk}
        if anchor is not None:
            payload["after"] = anchor
        response = notion._client.patch(
            f"/blocks/{parent_block_id}/children",
            json=payload,
        )
        response.raise_for_status()
        results = response.json().get("results", [])
        if results:
            anchor = str(results[-1]["id"])


def _block_text(block: dict[str, object]) -> str:
    block_type = str(block.get("type", ""))
    if block_type == "child_page":
        child_page = block.get("child_page", {})
        if isinstance(child_page, dict):
            return str(child_page.get("title", ""))
        return ""
    if block_type == "table":
        return "[table]"
    payload = block.get(block_type, {})
    if not isinstance(payload, dict):
        return ""
    rich_text = payload.get("rich_text", [])
    if not isinstance(rich_text, list):
        return ""
    return "".join(str(item.get("plain_text", "")) for item in rich_text)


def _update_text_block(
    notion: NotionClient,
    block: dict[str, object],
    text: str,
    *,
    checked: Optional[bool] = None,
) -> None:
    block_type = str(block.get("type", ""))
    block_id = str(block["id"])
    block_payload: dict[str, object] = {"rich_text": [_rich_text(text)]}
    if block_type == "to_do":
        block_payload["checked"] = checked if checked is not None else False
    payload: dict[str, object] = {block_type: block_payload}
    response = notion._client.patch(f"/blocks/{block_id}", json=payload)
    response.raise_for_status()


def _expect_block(
    children: list[dict[str, object]],
    index: int,
    expected_type: str,
) -> dict[str, object]:
    try:
        block = children[index]
    except IndexError as exc:
        raise RuntimeError(f"Eryze OS page is missing expected block at index {index}") from exc
    actual_type = str(block.get("type", ""))
    if actual_type != expected_type:
        raise RuntimeError(
            f"Eryze OS page shape changed unexpectedly at index {index}: expected {expected_type}, found {actual_type}"
        )
    return block


def _find_heading_block(
    children: list[dict[str, object]],
    titles: set[str],
) -> Optional[dict[str, object]]:
    for block in children:
        block_type = str(block.get("type", ""))
        if not block_type.startswith("heading_"):
            continue
        if _block_text(block) in titles:
            return block
    return None


def _find_next_block_of_type(
    children: list[dict[str, object]],
    start_index: int,
    block_type: str,
) -> Optional[dict[str, object]]:
    for block in children[start_index + 1 :]:
        if str(block.get("type", "")) == block_type:
            return block
        if str(block.get("type", "")).startswith("heading_"):
            break
    return None


def _find_divider_after(
    children: list[dict[str, object]],
    start_index: int,
) -> Optional[dict[str, object]]:
    for block in children[start_index + 1 :]:
        if str(block.get("type", "")) == "divider":
            return block
    return None


def _find_first_child_page_index(children: list[dict[str, object]]) -> Optional[int]:
    return next(
        (index for index, block in enumerate(children) if block.get("type") == "child_page"),
        None,
    )


def _block_cost(block: dict[str, object]) -> int:
    nested = block.get("children")
    if nested is None and block.get("type") == "table":
        table = block.get("table", {})
        if isinstance(table, dict):
            nested = table.get("children")
    children = nested if isinstance(nested, list) else []
    if not isinstance(children, list):
        return 1
    return 1 + sum(_block_cost(child) for child in children if isinstance(child, dict))


def _chunk_children(
    children: list[dict[str, object]],
    max_blocks: int = 90,
) -> list[list[dict[str, object]]]:
    chunks: list[list[dict[str, object]]] = []
    current: list[dict[str, object]] = []
    current_cost = 0
    for child in children:
        child_cost = _block_cost(child)
        if current and current_cost + child_cost > max_blocks:
            chunks.append(current)
            current = []
            current_cost = 0
        current.append(child)
        current_cost += child_cost
    if current:
        chunks.append(current)
    return chunks


def _replace_page_children(notion: NotionClient, page_id: str, children: list[dict[str, object]]) -> None:
    response = notion._client.get(f"/blocks/{page_id}/children")
    response.raise_for_status()
    for block in response.json().get("results", []):
        block_id = str(block["id"])
        archive_response = notion._client.patch(f"/blocks/{block_id}", json={"archived": True})
        archive_response.raise_for_status()
    for chunk in _chunk_children(children):
        append_response = notion._client.patch(
            f"/blocks/{page_id}/children",
            json={"children": chunk},
        )
        append_response.raise_for_status()


def _upsert_workspace_page(
    notion: NotionClient,
    store: RuntimeStore,
    registry_key: str,
    title: str,
    children: list[dict[str, object]],
) -> str:
    existing = store.get_notion_resource(registry_key)
    page_id = existing.notion_id if existing is not None else _find_workspace_page(notion, title)
    if page_id is None:
        response = notion._client.post(
            "/pages",
            json={
                "parent": {"type": "page_id", "page_id": notion.parent_page_id},
                "properties": {"title": {"title": [notion._text(title)]}},
                "children": children,
            },
        )
        response.raise_for_status()
        page_id = str(response.json()["id"])
    else:
        notion._client.patch(
            f"/pages/{page_id}",
            json={"properties": {"title": {"title": [notion._text(title)]}}},
        ).raise_for_status()
        _replace_page_children(notion, page_id, children)
    store.register_notion_resource(registry_key, "page", page_id)
    return page_id


def _require_registry_entry(entry: Optional[NotionRegistryEntry], key: str) -> NotionRegistryEntry:
    if entry is None:
        raise RuntimeError(f"Notion databases must be bootstrapped before syncing external projects. Missing: {key}")
    return entry


def _project_properties(snapshot: ProjectSnapshot, sync_marker: str) -> dict[str, object]:
    return {
        "Name": {"title": [NotionClient._text(snapshot.display_name)]},
        "Status": {"status": {"name": snapshot.status_label}},
        "Stage": {"select": {"name": snapshot.stage_label}},
        "Awaiting Feedback": {"checkbox": snapshot.awaiting_feedback},
        "Objective": {"rich_text": [NotionClient._text(snapshot.objective)]},
        "Last Run": {"rich_text": [NotionClient._text(f"Status sync {sync_marker}")]},
    }


def _task_properties(snapshot: ProjectSnapshot, project_page_id: str) -> dict[str, object]:
    next_review = utc_now() + timedelta(days=3 if snapshot.awaiting_feedback else 7)
    return {
        "Title": {"title": [NotionClient._text(snapshot.task_title)]},
        "Project ID": {"rich_text": [NotionClient._text(project_page_id)]},
        "Project": {"relation": [{"id": project_page_id}]},
        "Status": {"status": {"name": snapshot.status_label}},
        "Ready for Run": {"checkbox": False},
        "Stage": {"select": {"name": snapshot.stage_label}},
        "Blocked": {"checkbox": snapshot.awaiting_feedback},
        "Awaiting Feedback": {"checkbox": snapshot.awaiting_feedback},
        "Owner": {"rich_text": [NotionClient._text("Anastasia")]},
        "Next Review": {"date": {"start": next_review.date().isoformat()}},
        "Goal": {"rich_text": [NotionClient._text(snapshot.task_goal)]},
        "Type": {"select": {"name": "Ops"}},
        "Constraints": {"rich_text": [NotionClient._text("\n".join(snapshot.task_constraints))]},
        "Acceptance Criteria": {
            "rich_text": [NotionClient._text("\n".join(snapshot.task_acceptance))]
        },
        "Workspace Path": {"rich_text": [NotionClient._text(str(snapshot.repo_path))]},
        "Approval Policy": {"select": {"name": "Manual"}},
    }


def _memory_item(snapshot: ProjectSnapshot, sync_marker: str) -> MemoryItem:
    return MemoryItem(
        memory_id=f"mem-{snapshot.slug}-snapshot-{sync_marker}",
        run_id=f"external-project-sync-{snapshot.slug}-{sync_marker}",
        title=snapshot.memory_title,
        scope="Project",
        content=snapshot.memory_content,
        review_date=utc_now() + timedelta(days=30),
        source_run=f"external-project-sync-{snapshot.slug}-{sync_marker}",
    )


def _decision(snapshot: ProjectSnapshot, sync_marker: str) -> DecisionRecord:
    return DecisionRecord(
        decision_id=f"dec-{snapshot.slug}-snapshot-{sync_marker}",
        title=snapshot.decision_title,
        reason=snapshot.decision_reason,
        impact=snapshot.decision_impact,
        reversible=True,
        linked_run=f"external-project-sync-{snapshot.slug}-{sync_marker}",
    )


def _render_markdown(snapshots: list[ProjectSnapshot], sync_marker: str) -> str:
    lines = [
        "# External Project Status",
        "",
        f"Updated: {sync_marker}",
        "",
        "This document keeps non-EryzeOS sibling repos visible to the team agents working from EryzeOS.",
        "",
    ]
    for snapshot in snapshots:
        lines.extend(
            [
                f"## {snapshot.display_name}",
                "",
                f"- Path: `{snapshot.repo_path}`",
                f"- Remote: `{snapshot.remote_url}`",
                f"- Branch: `{snapshot.branch}`",
                f"- Status: `{snapshot.status_label}`",
                f"- Stage: `{snapshot.stage_label}`",
                f"- Awaiting feedback: `{'Yes' if snapshot.awaiting_feedback else 'No'}`",
                f"- Priority: `{snapshot.priority_label}`",
                f"- Operator focus: {snapshot.priority_summary}",
                f"- Summary: {snapshot.summary}",
                "",
                "### Stack",
                "",
                *[f"- {item}" for item in snapshot.stack],
                "",
                "### Repo State",
                "",
                *[f"- {item}" for item in snapshot.repo_state],
                "",
                "### Risks",
                "",
                *[f"- {item}" for item in snapshot.risks],
                "",
                "### Blockers",
                "",
                *[f"- {item}" for item in snapshot.blockers],
                "",
                "### Next Actions",
                "",
                *[f"- {item}" for item in snapshot.next_actions],
                "",
            ]
        )
    return "\n".join(lines).strip() + "\n"


def sync_external_projects(
    settings: Settings,
    root: Path = DEFAULT_ROOT,
    doc_path: Path = DEFAULT_DOC_PATH,
) -> ExternalProjectSyncResult:
    sync_marker = utc_now().strftime("%Y-%m-%d")
    snapshots = _project_snapshots(root, sync_marker)
    doc_path.write_text(_render_markdown(snapshots, sync_marker), encoding="utf-8")

    store = RuntimeStore(settings.database_path)
    store.initialize()
    notion = NotionClient(
        token=settings.notion_token,
        notion_version=settings.notion_version,
        parent_page_id=settings.notion_parent_page_id,
    )

    projects_db = _require_registry_entry(
        store.get_notion_resource("database:projects"),
        "database:projects",
    )
    tasks_db = _require_registry_entry(
        store.get_notion_resource("database:tasks"),
        "database:tasks",
    )
    memory_db = _require_registry_entry(
        store.get_notion_resource("database:memory"),
        "database:memory",
    )
    decisions_db = _require_registry_entry(
        store.get_notion_resource("database:decisions"),
        "database:decisions",
    )
    runs_db = _require_registry_entry(
        store.get_notion_resource("database:runs"),
        "database:runs",
    )
    approvals_db = _require_registry_entry(
        store.get_notion_resource("database:approvals"),
        "database:approvals",
    )
    notion.ensure_projects_schema(projects_db.notion_id)
    notion.ensure_tasks_schema(tasks_db.notion_id, projects_db.notion_id)

    project_pages: dict[str, str] = {}
    task_pages: dict[str, str] = {}
    memory_pages: dict[str, str] = {}
    decision_pages: dict[str, str] = {}
    page_links: dict[str, dict[str, str]] = {}

    for snapshot in snapshots:
        project_key = f"page:project:{snapshot.slug}"
        existing_project = store.get_notion_resource(project_key)
        project_page_id = notion._upsert_page(
            projects_db.notion_id,
            existing_project.notion_id if existing_project else None,
            _project_properties(snapshot, sync_marker),
        )
        store.register_notion_resource(project_key, "project", project_page_id)
        project_pages[snapshot.slug] = _notion_url(project_page_id)

        task_key = f"page:task:{snapshot.slug}:status-sync"
        existing_task = store.get_notion_resource(task_key)
        task_page_id = notion._upsert_page(
            tasks_db.notion_id,
            existing_task.notion_id if existing_task else None,
            _task_properties(snapshot, project_page_id),
        )
        store.register_notion_resource(task_key, "task", task_page_id)
        task_pages[snapshot.slug] = _notion_url(task_page_id)

        memory_key = f"page:memory:{snapshot.slug}:snapshot"
        existing_memory = store.get_notion_resource(memory_key)
        memory_page_id = notion.upsert_memory_page(
            memory_db.notion_id,
            existing_memory.notion_id if existing_memory else None,
            _memory_item(snapshot, sync_marker),
        )
        store.register_notion_resource(memory_key, "memory", memory_page_id)
        memory_pages[snapshot.slug] = _notion_url(memory_page_id)

        decision_key = f"page:decision:{snapshot.slug}:snapshot"
        existing_decision = store.get_notion_resource(decision_key)
        decision_page_id = notion.upsert_decision_page(
            decisions_db.notion_id,
            existing_decision.notion_id if existing_decision else None,
            _decision(snapshot, sync_marker),
        )
        store.register_notion_resource(decision_key, "decision", decision_page_id)
        decision_pages[snapshot.slug] = _notion_url(decision_page_id)

        page_links[snapshot.slug] = {
            "project": _notion_url(project_page_id),
            "task": _notion_url(task_page_id),
            "memory": _notion_url(memory_page_id),
            "decision": _notion_url(decision_page_id),
        }

    databases = {
        "Projects": _notion_url(projects_db.notion_id),
        "Tasks": _notion_url(tasks_db.notion_id),
        "Runs": _notion_url(runs_db.notion_id),
        "Approvals": _notion_url(approvals_db.notion_id),
        "Memory": _notion_url(memory_db.notion_id),
        "Decisions": _notion_url(decisions_db.notion_id),
    }

    recent_runs = store.list_runs(limit=24)
    recent_events = store.list_recent_events(limit=40)
    recent_approvals = store.list_approval_requests(limit=12)
    recent_memory_items = store.list_memory_items()
    runs_by_id = {run.run_id: run for run in recent_runs}
    last_change_by_run = _last_change_map(recent_events)
    active_run_count = len(
        [
            run
            for run in recent_runs
            if run.state not in {RunState.COMPLETED, RunState.FAILED}
        ]
    )
    pending_approval_count = len(
        [
            approval
            for approval in recent_approvals
            if approval.status == ApprovalStatus.PENDING
        ]
    )
    latest_change = recent_events[0].created_at if recent_events else None
    planner_rows = _agent_activity_rows("planner", recent_events, runs_by_id)
    builder_rows = _agent_activity_rows("builder", recent_events, runs_by_id)
    tester_rows = _agent_activity_rows("qa", recent_events, runs_by_id)
    memory_rows = _agent_activity_rows("memory", recent_events, runs_by_id)

    priority_snapshots = sorted(snapshots, key=lambda snapshot: snapshot.priority_rank)
    high_priority = [snapshot for snapshot in priority_snapshots if snapshot.priority_label == "High"]
    existing_studio_page = store.get_notion_resource("page:dashboard:studio")
    existing_external_page = store.get_notion_resource("page:dashboard:external-repos")
    studio_dashboard_url = _notion_url(existing_studio_page.notion_id) if existing_studio_page else None
    external_dashboard_url = _notion_url(existing_external_page.notion_id) if existing_external_page else None

    planner_hub_url = _notion_url(
        _upsert_workspace_page(
            notion,
            store,
            "page:hub:planner",
            "EryzeOS Planner Hub",
            _agent_hub_children(
                title="Planner Hub",
                emoji="🧭",
                overview="The planner turns Notion tasks into bounded execution briefs for the rest of EryzeOS.",
                role_summary="Owns task interpretation, scope framing, and the handoff into building.",
                recent_rows=planner_rows,
                outputs=[
                    "A concise execution brief for the current task.",
                    "A checklist that the builder and auditor can use as shared acceptance criteria.",
                    "A failure summary when planning cannot produce a workable prompt.",
                ],
                operator_checks=[
                    "Prompts should be specific enough that Builder work is bounded.",
                    "Acceptance criteria should match what you actually want approved later.",
                    "Repeated planner failures usually mean the task goal is still too vague.",
                ],
                reference_rows=_agent_reference_rows(
                    [
                        ("Studio Dashboard", studio_dashboard_url),
                        ("Runs Database", databases["Runs"]),
                        ("Tasks Database", databases["Tasks"]),
                    ]
                ),
            ),
        )
    )
    builder_hub_url = _notion_url(
        _upsert_workspace_page(
            notion,
            store,
            "page:hub:builder",
            "EryzeOS Builder Hub",
            _agent_hub_children(
                title="Builder Hub",
                emoji="🛠️",
                overview="The builder runs Codex in sandbox workspaces, captures transcripts, and prepares reviewable patches.",
                role_summary="Owns code execution, patch generation, and patch application after approval.",
                recent_rows=builder_rows,
                outputs=[
                    "Patch artifacts generated from the sandbox workspace.",
                    "A Codex transcript and last-message summary for review.",
                    "Approval requests that bind the patch digest to the target workspace.",
                ],
                operator_checks=[
                    "Builder changes should stay inside allowed paths.",
                    "Approval summaries should be specific enough to review without opening every artifact.",
                    "Repeated builder failures often mean the planner brief still needs tightening.",
                ],
                reference_rows=_agent_reference_rows(
                    [
                        ("Studio Dashboard", studio_dashboard_url),
                        ("Approvals Database", databases["Approvals"]),
                        ("Runs Database", databases["Runs"]),
                    ]
                ),
                extra_sections=[
                    _heading(2, "Approval Snapshot"),
                    _table(
                        ["Approval", "Run", "Status", "Action", "Requested", "Decided"],
                        _approval_rows(recent_approvals),
                    ),
                ],
            ),
        )
    )
    tester_hub_url = _notion_url(
        _upsert_workspace_page(
            notion,
            store,
            "page:hub:tester-auditor",
            "EryzeOS Tester & Auditor Hub",
            _agent_hub_children(
                title="Tester & Auditor Hub",
                emoji="🧪",
                overview="The tester/auditor is the safety lane between patch generation and human approval.",
                role_summary="Owns QA findings, allowed-path validation, and the final safety read before approval.",
                recent_rows=tester_rows,
                outputs=[
                    "QA summaries that explain whether a run is safe to approve.",
                    "Findings that stop risky or incomplete patches before apply.",
                    "A tighter definition of what still needs review when QA is sparse.",
                ],
                operator_checks=[
                    "If this page is quiet, confirm whether recent runs skipped standalone QA events.",
                    "Approval should only happen after the auditor view is understandable.",
                    "Any mismatch between acceptance criteria and patch content belongs here.",
                ],
                reference_rows=_agent_reference_rows(
                    [
                        ("Studio Dashboard", studio_dashboard_url),
                        ("Approvals Database", databases["Approvals"]),
                        ("Runs Database", databases["Runs"]),
                    ]
                ),
                extra_sections=[
                    _callout(
                        "This runtime currently records few dedicated `qa` events, so a quiet page usually means review happened inside the builder-to-approval path rather than a separate auditor stage.",
                        "🧪",
                    ),
                ],
            ),
        )
    )
    memory_hub_url = _notion_url(
        _upsert_workspace_page(
            notion,
            store,
            "page:hub:memory",
            "EryzeOS Memory Hub",
            _agent_hub_children(
                title="Memory Hub",
                emoji="🧠",
                overview="Memory keeps completed runs, lessons, and decision traces discoverable inside EryzeOS.",
                role_summary="Owns post-run summaries, durable memory items, and decision snapshots for future reuse.",
                recent_rows=memory_rows,
                outputs=[
                    "Project memory items with review dates.",
                    "Decision records linked back to the run that produced them.",
                    "A compressed history of what has already been learned or stabilized.",
                ],
                operator_checks=[
                    "Important completed work should leave a memory entry.",
                    "Decision pages should explain why a direction was chosen, not just what changed.",
                    "If memory is stale, the team loses context and starts re-deciding old work.",
                ],
                reference_rows=_agent_reference_rows(
                    [
                        ("Studio Dashboard", studio_dashboard_url),
                        ("Memory Database", databases["Memory"]),
                        ("Decisions Database", databases["Decisions"]),
                    ]
                ),
                extra_sections=[
                    _heading(2, "Recent Memory Items"),
                    _table(
                        ["Title", "Source Run", "Review Date", "Content"],
                        _memory_rows(recent_memory_items),
                    ),
                    _heading(2, "Recent Completed Runs"),
                    _table(
                        ["Run", "Task", "Finished", "Summary"],
                        _completed_run_rows(recent_runs),
                    ),
                ],
            ),
        )
    )

    studio_children = [
        _heading(1, "EryzeOS Studio Dashboard"),
        _paragraph(f"Updated {sync_marker}."),
        _callout(
            f"Operator view: {active_run_count} active runs, {pending_approval_count} pending approvals, "
            f"{len(priority_snapshots)} tracked external repos, {len(high_priority)} high-priority external repos. "
            f"Last runtime change: {_utc_stamp(latest_change)}. Current top external focus: {priority_snapshots[0].display_name}.",
            "🎯",
        ),
        _heading(2, "Main Views"),
        _paragraph("Use this page as the operational home, then jump into the focused hubs when you need deeper context."),
        _table(
            ["View", "What It Answers", "Open"],
            _navigation_rows(
                [
                    ("Operations Snapshot", "What is live right now across tasks, runs, and approvals.", "Studio Dashboard", studio_dashboard_url),
                    ("Approvals", "What needs human sign-off right now.", "Approvals Database", databases["Approvals"]),
                    ("Planner Hub", "What the planner is shaping and handing off.", "Planner Hub", planner_hub_url),
                    ("Builder Hub", "What the builder changed and what is ready for review.", "Builder Hub", builder_hub_url),
                    ("Tester / Auditor Hub", "What the safety lane is validating before approval.", "Tester & Auditor Hub", tester_hub_url),
                    ("Memory Hub", "What the OS has already learned and decided.", "Memory Hub", memory_hub_url),
                    ("External Repos", "What sibling repos need attention outside the core OS.", "External Repos Dashboard", external_dashboard_url),
                    ("Runs Ledger", "What changed recently inside the runtime.", "Runs Database", databases["Runs"]),
                    ("Task Queue", "What work is available to claim next.", "Tasks Database", databases["Tasks"]),
                ]
            ),
        ),
        _heading(2, "OS Workflow"),
        _paragraph("This is the current intended flow from intake to durable knowledge."),
        _table(
            ["Stage", "Owner", "What Happens", "Operator Check"],
            _workflow_rows(),
        ),
        _heading(2, "Runtime Views"),
        _paragraph("These are generated operator tables from the local EryzeOS runtime ledger."),
        _heading(3, "In Progress"),
        _table(
            ["Task", "Run", "State", "Current Agent", "Last Change", "Summary"],
            _active_run_rows(recent_runs, last_change_by_run),
        ),
        _heading(3, "Recent Changes"),
        _table(
            ["When", "Run", "Task", "Actor", "Change", "Detail"],
            [
                _recent_change_row(event, runs_by_id)
                for event in recent_events[:8]
            ]
            or [_empty_row(6, "No runtime changes yet")],
        ),
        _heading(3, "Approval Queue"),
        _table(
            ["Approval", "Run", "Status", "Action", "Requested", "Decided"],
            _approval_rows(recent_approvals),
        ),
        _heading(2, "Agent Lanes"),
        _heading(3, "Planner"),
        _table(
            ["When", "Run", "Task", "State", "Summary"],
            planner_rows,
        ),
        _heading(3, "Builder"),
        _table(
            ["When", "Run", "Task", "State", "Summary"],
            builder_rows,
        ),
        _heading(3, "Tester / Auditor"),
        _table(
            ["When", "Run", "Task", "State", "Summary"],
            tester_rows,
        ),
        _heading(3, "Memory"),
        _table(
            ["When", "Run", "Task", "State", "Summary"],
            memory_rows,
        ),
        _heading(2, "Agent Hubs"),
        _paragraph("Open the dedicated hub pages when you want a cleaner view by agent instead of one mixed operations page."),
        _table(
            ["Agent", "Focus", "Open"],
            _navigation_rows(
                [
                    ("Planner", "Task framing, prompt shaping, and handoff clarity.", "Planner Hub", planner_hub_url),
                    ("Builder", "Sandbox execution, patch generation, and approval packaging.", "Builder Hub", builder_hub_url),
                    ("Tester / Auditor", "QA, guardrails, and review confidence before apply.", "Tester & Auditor Hub", tester_hub_url),
                    ("Memory", "Learned context, decisions, and completed run summaries.", "Memory Hub", memory_hub_url),
                ]
            ),
        ),
        _heading(2, "Priority Queue"),
    ]
    for snapshot in priority_snapshots:
        studio_children.extend(
            [
                _heading(3, f"{snapshot.display_name} ({snapshot.priority_label})"),
                _paragraph(snapshot.priority_summary),
                _paragraph("Open status task", url=page_links[snapshot.slug]["task"]),
                _bullet(f"Stage: {snapshot.stage_label}"),
                _bullet(f"Awaiting feedback: {'Yes' if snapshot.awaiting_feedback else 'No'}"),
                _bullet(f"Primary blocker: {snapshot.blockers[0]}"),
                _bullet(f"Next action: {snapshot.next_actions[0]}"),
            ]
        )

    studio_children.extend(
        [
        _heading(2, "Current Blockers"),
        ]
    )
    for snapshot in priority_snapshots:
        studio_children.extend(
            [
                _paragraph(snapshot.display_name, url=page_links[snapshot.slug]["project"]),
                *[_bullet(item) for item in snapshot.blockers],
            ]
        )

    studio_children.extend(
        [
        _heading(2, "Next Actions This Week"),
        ]
    )
    for snapshot in priority_snapshots:
        studio_children.extend(
            [
                _paragraph(snapshot.display_name, url=page_links[snapshot.slug]["task"]),
                *[_bullet(item) for item in snapshot.next_actions],
            ]
        )

    studio_children.extend(
        [
        _heading(2, "Core databases"),
        *[_paragraph(name, url=url) for name, url in databases.items()],
        _heading(2, "Tracked external repos"),
        ]
    )
    for snapshot in priority_snapshots:
        studio_children.extend(
            [
                _paragraph(snapshot.display_name, url=page_links[snapshot.slug]["project"]),
                _bullet(f"Priority: {snapshot.priority_label}"),
                _bullet(f"Stage: {snapshot.stage_label}"),
                _bullet(f"Awaiting feedback: {'Yes' if snapshot.awaiting_feedback else 'No'}"),
                _bullet(snapshot.summary),
                _bullet(f"Repo path: {snapshot.repo_path}"),
            ]
        )

    external_children = [
        _heading(1, "External Repos Dashboard"),
        _paragraph(
            "Operational summary for sibling repos that EryzeOS team agents should keep in context."
        ),
        _callout(
            "Use this page as the team’s operator snapshot: start with the highest-priority repo, clear active blockers, then work the next action list.",
            "🧭",
        ),
        _heading(2, "Cross-Project Priorities"),
    ]
    for snapshot in priority_snapshots:
        external_children.extend(
            [
                _paragraph(snapshot.display_name, url=page_links[snapshot.slug]["project"]),
                _bullet(f"Priority: {snapshot.priority_label}"),
                _bullet(f"Stage: {snapshot.stage_label}"),
                _bullet(f"Awaiting feedback: {'Yes' if snapshot.awaiting_feedback else 'No'}"),
                _bullet(f"Operator focus: {snapshot.priority_summary}"),
                _bullet(f"Primary blocker: {snapshot.blockers[0]}"),
            ]
        )

    external_children.extend([_heading(2, "Project Scorecards")])
    for snapshot in priority_snapshots:
        external_children.extend(
            [
                _heading(3, f"{snapshot.display_name} ({snapshot.priority_label})"),
                _paragraph(snapshot.summary),
                _callout(f"Operator focus: {snapshot.priority_summary}", "📌"),
                _paragraph("Project page", url=page_links[snapshot.slug]["project"]),
                _paragraph("Current status task", url=page_links[snapshot.slug]["task"]),
                _paragraph("Knowledge snapshot", url=page_links[snapshot.slug]["memory"]),
                _paragraph("Decision snapshot", url=page_links[snapshot.slug]["decision"]),
                _bullet(f"Stage: {snapshot.stage_label}"),
                _bullet(f"Awaiting feedback: {'Yes' if snapshot.awaiting_feedback else 'No'}"),
                _bullet(f"Branch: {snapshot.branch}"),
                _bullet(f"Repo path: {snapshot.repo_path}"),
                _heading(3, "Blockers"),
                *[_bullet(item) for item in snapshot.blockers],
                _heading(3, "Risks"),
                *[_bullet(f"Risk: {item}") for item in snapshot.risks],
                _heading(3, "Next actions"),
                *[_bullet(f"Next: {item}") for item in snapshot.next_actions],
            ]
        )

    dashboard_pages = {
        "studio": _notion_url(
            _upsert_workspace_page(
                notion,
                store,
                "page:dashboard:studio",
                "EryzeOS Studio Dashboard",
                studio_children,
            )
        ),
        "external_repos": _notion_url(
            _upsert_workspace_page(
                notion,
                store,
                "page:dashboard:external-repos",
                "EryzeOS External Repos Dashboard",
                external_children,
            )
        ),
        "planner_hub": planner_hub_url,
        "builder_hub": builder_hub_url,
        "tester_auditor_hub": tester_hub_url,
        "memory_hub": memory_hub_url,
    }

    return ExternalProjectSyncResult(
        sync_marker=sync_marker,
        doc_path=str(doc_path),
        synced_projects=[snapshot.display_name for snapshot in snapshots],
        project_pages=project_pages,
        task_pages=task_pages,
        memory_pages=memory_pages,
        decision_pages=decision_pages,
        dashboard_pages=dashboard_pages,
    )


def sync_hq_eryze_os_page(
    settings: Settings,
    root: Path = DEFAULT_ROOT,
    doc_path: Path = DEFAULT_DOC_PATH,
) -> HqPageSyncResult:
    _ = doc_path
    sync_marker = utc_now().strftime("%Y-%m-%d")
    snapshots = _project_snapshots(root, sync_marker)

    store = RuntimeStore(settings.database_path)
    store.initialize()
    notion = NotionClient(
        token=settings.notion_token,
        notion_version=settings.notion_version,
        parent_page_id=settings.notion_parent_page_id,
    )

    projects_db = _require_registry_entry(
        store.get_notion_resource("database:projects"),
        "database:projects",
    )
    tasks_db = _require_registry_entry(
        store.get_notion_resource("database:tasks"),
        "database:tasks",
    )
    runs_db = _require_registry_entry(
        store.get_notion_resource("database:runs"),
        "database:runs",
    )
    approvals_db = _require_registry_entry(
        store.get_notion_resource("database:approvals"),
        "database:approvals",
    )
    memory_db = _require_registry_entry(
        store.get_notion_resource("database:memory"),
        "database:memory",
    )
    decisions_db = _require_registry_entry(
        store.get_notion_resource("database:decisions"),
        "database:decisions",
    )
    studio_dashboard = _require_registry_entry(
        store.get_notion_resource("page:dashboard:studio"),
        "page:dashboard:studio",
    )
    external_dashboard = _require_registry_entry(
        store.get_notion_resource("page:dashboard:external-repos"),
        "page:dashboard:external-repos",
    )
    planner_hub = _require_registry_entry(
        store.get_notion_resource("page:hub:planner"),
        "page:hub:planner",
    )
    builder_hub = _require_registry_entry(
        store.get_notion_resource("page:hub:builder"),
        "page:hub:builder",
    )
    tester_hub = _require_registry_entry(
        store.get_notion_resource("page:hub:tester-auditor"),
        "page:hub:tester-auditor",
    )
    memory_hub = _require_registry_entry(
        store.get_notion_resource("page:hub:memory"),
        "page:hub:memory",
    )
    demo_project = _require_registry_entry(
        store.get_notion_resource("page:project:demo"),
        "page:project:demo",
    )
    demo_task = _require_registry_entry(
        store.get_notion_resource("page:task:demo"),
        "page:task:demo",
    )

    legacy_page_entry = store.get_notion_resource("page:hq:eryze-os")
    legacy_page_id = (
        legacy_page_entry.notion_id
        if legacy_page_entry is not None
        else _find_child_page(notion, settings.eryze_hq_page_id, settings.eryze_hq_os_page_title)
    )
    if legacy_page_id is None:
        raise RuntimeError(
            f"Could not find '{settings.eryze_hq_os_page_title}' under the configured Eryze HQ page."
        )

    store.register_notion_resource("page:hq:root", "page", settings.eryze_hq_page_id)
    store.register_notion_resource("page:hq:eryze-os", "page", legacy_page_id)
    notion.ensure_projects_schema(projects_db.notion_id)
    notion.ensure_tasks_schema(tasks_db.notion_id, projects_db.notion_id)

    notion.update_page(
        demo_project.notion_id,
        {
            "Name": {"title": [NotionClient._text("Eryze HQ Operating System")]},
            "Status": {"status": {"name": "In progress"}},
            "Stage": {"select": {"name": "Development"}},
            "Awaiting Feedback": {"checkbox": False},
            "Objective": {
                "rich_text": [
                    NotionClient._text(
                        "Use Eryze HQ itself as the operating-system home for planning, approvals, knowledge, and ecosystem visibility."
                    )
                ]
            },
            "Last Run": {"rich_text": [NotionClient._text(f"HQ sync {sync_marker}")]},
        },
    )
    notion.update_page(
        demo_task.notion_id,
        {
            "Title": {"title": [NotionClient._text("Promote Eryze HQ into the OS home")]},
            "Project ID": {"rich_text": [NotionClient._text(demo_project.notion_id)]},
            "Project": {"relation": [{"id": demo_project.notion_id}]},
            "Status": {"status": {"name": "Done"}},
            "Ready for Run": {"checkbox": False},
            "Stage": {"select": {"name": "Development"}},
            "Blocked": {"checkbox": False},
            "Awaiting Feedback": {"checkbox": False},
            "Owner": {"rich_text": [NotionClient._text("Anastasia")]},
            "Next Review": {
                "date": {"start": (utc_now() + timedelta(days=14)).date().isoformat()}
            },
            "Goal": {
                "rich_text": [
                    NotionClient._text(
                        "Reshape the HQ root so it functions as the Eryze OS cockpit instead of treating OS as a separate child project."
                    )
                ]
            },
            "Constraints": {
                "rich_text": [
                    NotionClient._text(
                        "Preserve the broader HQ workspace while moving the OS core pages and databases into direct HQ context."
                    )
                ]
            },
            "Acceptance Criteria": {
                "rich_text": [
                    NotionClient._text(
                        "HQ root shows operating dashboard, database links, and direct OS core pages."
                    )
                ]
            },
            "Workspace Path": {"rich_text": [NotionClient._text(str(root / "eryze-os"))]},
            "Approval Policy": {"select": {"name": "Manual"}},
        },
    )

    page_links: dict[str, dict[str, str]] = {}
    for snapshot in snapshots:
        project_page = _require_registry_entry(
            store.get_notion_resource(f"page:project:{snapshot.slug}"),
            f"page:project:{snapshot.slug}",
        )
        task_page = _require_registry_entry(
            store.get_notion_resource(f"page:task:{snapshot.slug}:status-sync"),
            f"page:task:{snapshot.slug}:status-sync",
        )
        memory_page = _require_registry_entry(
            store.get_notion_resource(f"page:memory:{snapshot.slug}:snapshot"),
            f"page:memory:{snapshot.slug}:snapshot",
        )
        decision_page = _require_registry_entry(
            store.get_notion_resource(f"page:decision:{snapshot.slug}:snapshot"),
            f"page:decision:{snapshot.slug}:snapshot",
        )
        page_links[snapshot.slug] = {
            "project": _notion_url(project_page.notion_id),
            "task": _notion_url(task_page.notion_id),
            "memory": _notion_url(memory_page.notion_id),
            "decision": _notion_url(decision_page.notion_id),
        }

    linked_pages = {
        "hq_root": _notion_url(settings.eryze_hq_page_id),
        "studio_dashboard": _notion_url(studio_dashboard.notion_id),
        "external_repos_dashboard": _notion_url(external_dashboard.notion_id),
        "planner_hub": _notion_url(planner_hub.notion_id),
        "builder_hub": _notion_url(builder_hub.notion_id),
        "tester_auditor_hub": _notion_url(tester_hub.notion_id),
        "memory_hub": _notion_url(memory_hub.notion_id),
        "projects_database": _notion_url(projects_db.notion_id),
        "tasks_database": _notion_url(tasks_db.notion_id),
        "runs_database": _notion_url(runs_db.notion_id),
        "approvals_database": _notion_url(approvals_db.notion_id),
        "memory_database": _notion_url(memory_db.notion_id),
        "decisions_database": _notion_url(decisions_db.notion_id),
        "hq_os_project": _notion_url(demo_project.notion_id),
        "hq_os_task": _notion_url(demo_task.notion_id),
    }

    legacy_children = _list_block_children(notion, legacy_page_id)
    core_page_titles = {
        "Brand Identity",
        "Operations & SOPs",
        "Branding & Marketing",
        "Templates",
        "Eryze GPT Setup",
    }
    moved_core_pages: dict[str, str] = {}
    for block in legacy_children:
        if block.get("type") != "child_page":
            continue
        title = _block_text(block)
        if title not in core_page_titles:
            continue
        moved_core_pages[title] = _notion_url(str(block["id"]))
        _move_page(notion, str(block["id"]), settings.eryze_hq_page_id)

    _update_page_title(notion, legacy_page_id, "OS Legacy Notes")
    _replace_page_children(
        notion,
        legacy_page_id,
        [
            _heading(1, "🗃️ OS Legacy Notes"),
            _callout(
                "Eryze HQ is now the main Eryze OS home. This page remains as a light archive so older links do not lose context.",
                "🗃️",
            ),
            _paragraph("Open the HQ root for the active operating dashboard and direct system navigation.", url=linked_pages["hq_root"]),
            _table(
                ["Primary Home", "Open"],
                [
                    [("Eryze HQ", linked_pages["hq_root"]), ("Open", linked_pages["hq_root"])],
                    [("Studio Dashboard", linked_pages["studio_dashboard"]), ("Open", linked_pages["studio_dashboard"])],
                    [("External Repos Dashboard", linked_pages["external_repos_dashboard"]), ("Open", linked_pages["external_repos_dashboard"])],
                ],
            ),
        ],
    )

    recent_runs = store.list_runs(limit=24)
    recent_events = store.list_recent_events(limit=40)
    recent_approvals = store.list_approval_requests(limit=12)
    runs_by_id = {run.run_id: run for run in recent_runs}
    last_change_by_run = _last_change_map(recent_events)
    latest_change = recent_events[0].created_at if recent_events else None
    active_run_count = len(
        [
            run
            for run in recent_runs
            if run.state not in {RunState.COMPLETED, RunState.FAILED}
        ]
    )
    pending_approval_count = len(
        [
            approval
            for approval in recent_approvals
            if approval.status == ApprovalStatus.PENDING
        ]
    )
    planner_rows = _agent_activity_rows("planner", recent_events, runs_by_id)
    builder_rows = _agent_activity_rows("builder", recent_events, runs_by_id)
    tester_rows = _agent_activity_rows("qa", recent_events, runs_by_id)
    memory_rows = _agent_activity_rows("memory", recent_events, runs_by_id)
    root_children = _list_block_children(notion, settings.eryze_hq_page_id)

    heading_one = _expect_block(root_children, 0, "heading_1")
    overview_paragraphs = [
        block
        for block in root_children[1:6]
        if block.get("type") == "paragraph"
    ][:3]
    if len(overview_paragraphs) < 3:
        raise RuntimeError("Eryze HQ root page is missing its expected overview paragraph structure.")
    main_sections_heading = _find_heading_block(
        root_children,
        {"🗂️ Main Sections", "⚡ Quick Actions & Main Views"},
    )
    if main_sections_heading is None:
        raise RuntimeError("Eryze HQ root page is missing the main sections heading.")
    main_sections_index = root_children.index(main_sections_heading)
    main_sections_table = _find_next_block_of_type(root_children, main_sections_index, "table")
    if main_sections_table is None:
        raise RuntimeError("Eryze HQ root page is missing the main sections table.")

    projects_heading = _find_heading_block(
        root_children,
        {"📊 Projects Dashboard", "📚 Eryze Projects Database", "📚 Canonical Projects Database"},
    )
    if projects_heading is None:
        raise RuntimeError("Eryze HQ root page is missing the projects heading.")
    projects_index = root_children.index(projects_heading)
    projects_divider = _find_divider_after(root_children, projects_index)
    if projects_divider is None:
        raise RuntimeError("Eryze HQ root page is missing the divider after the projects section.")

    content_heading = _find_heading_block(
        root_children,
        {"🌠 Content", "🎨 Content, Brand & Publishing"},
    )
    if content_heading is None:
        raise RuntimeError("Eryze HQ root page is missing the content heading.")
    content_index = root_children.index(content_heading)
    content_note = next(
        (
            block
            for block in root_children[content_index + 1 :]
            if block.get("type") == "paragraph"
        ),
        None,
    )

    priorities_heading = _find_heading_block(
        root_children,
        {"🧠 Strategic Initiatives", "🎯 Current Priorities"},
    )
    if priorities_heading is None:
        raise RuntimeError("Eryze HQ root page is missing the priorities heading.")
    priorities_index = root_children.index(priorities_heading)
    priorities_divider = _find_divider_after(root_children, priorities_index)
    if priorities_divider is None:
        raise RuntimeError("Eryze HQ root page is missing the priorities divider.")
    priority_bullets = [
        block
        for block in root_children[priorities_index + 1 : root_children.index(priorities_divider)]
        if block.get("type") == "bulleted_list_item"
    ]
    if len(priority_bullets) < 4:
        raise RuntimeError("Eryze HQ root page is missing the expected priority bullets.")

    reference_heading = _find_heading_block(root_children, {"📚 Reference Links"})
    if reference_heading is None:
        raise RuntimeError("Eryze HQ root page is missing the reference heading.")
    reference_index = root_children.index(reference_heading)
    reference_table = _find_next_block_of_type(root_children, reference_index, "table")
    if reference_table is None:
        raise RuntimeError("Eryze HQ root page is missing the reference table.")
    reference_divider = _find_divider_after(root_children, reference_index)
    if reference_divider is None:
        raise RuntimeError("Eryze HQ root page is missing the divider after reference links.")

    _update_text_block(notion, heading_one, "⚙️ Eryze HQ Operating System")
    _update_text_block(
        notion,
        overview_paragraphs[0],
        "Eryze HQ is now the operating-system home for Eryze: it holds live status, approvals, knowledge, and direct access to the systems that run the ecosystem.",
    )
    _update_text_block(
        notion,
        overview_paragraphs[1],
        "Instead of treating Eryze OS as a separate child project, the HQ root now acts as the OS cockpit and keeps the most important operator views one click away.",
    )
    _update_text_block(
        notion,
        overview_paragraphs[2],
        "Use this page first for priorities, blockers, recent system changes, and database navigation, then drop into the deeper studio or system pages only when you need detail.",
    )

    _update_text_block(notion, main_sections_heading, "⚡ Quick Actions & Main Views")
    _archive_block(notion, str(main_sections_table["id"]))
    _append_children_after(
        notion,
        settings.eryze_hq_page_id,
        [
            _table(
                ["Action", "What It Helps With", "Open"],
                _navigation_rows(
                    [
                        (
                            "Open the operating cockpit",
                            "See active runs, recent change, approvals, and external priorities from one place.",
                            "Studio Dashboard",
                            linked_pages["studio_dashboard"],
                        ),
                        (
                            "Clear approvals",
                            "Review the human gate before any meaningful workspace change is applied.",
                            "Approvals Database",
                            linked_pages["approvals_database"],
                        ),
                        (
                            "Inspect the builder lane",
                            "See what Codex changed and what is waiting for review.",
                            "Builder Hub",
                            linked_pages["builder_hub"],
                        ),
                        (
                            "Check the auditor lane",
                            "Review QA signal before you trust a patch.",
                            "Tester & Auditor Hub",
                            linked_pages["tester_auditor_hub"],
                        ),
                        (
                            "Review external project priorities",
                            "Keep Pautalia, Livrea, and KidsGo World visible inside the same operating context.",
                            "External Repos Dashboard",
                            linked_pages["external_repos_dashboard"],
                        ),
                        (
                            "Open the HQ OS project record",
                            "See the internal project/task entry that now tracks HQ as the OS home.",
                            "HQ OS Project",
                            linked_pages["hq_os_project"],
                        ),
                    ]
                ),
            )
        ],
        after=str(main_sections_heading["id"]),
    )

    _update_text_block(notion, projects_heading, "📚 Canonical Projects Database")
    for block in root_children[projects_index + 1 : root_children.index(projects_divider)]:
        _archive_block(notion, str(block["id"]))
    _append_children_after(
        notion,
        settings.eryze_hq_page_id,
        [
            _callout(
                "This is now the single canonical projects source for HQ and OS. The old HQ-only projects block has been retired.",
                "🗂️",
            ),
            _paragraph(
                "Open the canonical Projects database",
                url=linked_pages["projects_database"],
            ),
            _table(
                ["Project", "Stage", "Awaiting Feedback", "Why It Exists", "Open"],
                [
                    [("Eryze HQ Operating System", linked_pages["hq_os_project"]), ("Development", None), ("No", None), ("Runs the HQ operating layer itself.", None), ("Project page", linked_pages["hq_os_project"])],
                    [("KidsGo World", page_links["kidsgo-world"]["project"]), ("Development", None), ("No", None), ("Manual-first pilot and Neon operator path.", None), ("Project page", page_links["kidsgo-world"]["project"])],
                    [("Livrea", page_links["livrea"]["project"]), ("Development", None), ("No", None), ("Mobile product stabilization and real-device proof.", None), ("Project page", page_links["livrea"]["project"])],
                    [("Pautalia", page_links["pautalia"]["project"]), ("Testing", None), ("Yes", None), ("Production runtime and lead-flow validation.", None), ("Project page", page_links["pautalia"]["project"])],
                ],
            ),
        ],
        after=str(projects_heading["id"]),
    )
    _update_text_block(notion, content_heading, "🎨 Content, Brand & Publishing")
    if content_note is not None:
        _update_text_block(
            notion,
            content_note,
            "These pages and databases carry the outward-facing brand and publishing systems, while the operating dashboard above keeps the internal coordination visible.",
        )

    _update_text_block(notion, priorities_heading, "🎯 Current Priorities")
    _update_text_block(
        notion,
        priority_bullets[0],
        f"KidsGo World -> {snapshots[0].priority_summary}",
    )
    _update_text_block(
        notion,
        priority_bullets[1],
        f"Livrea -> {snapshots[1].priority_summary}",
    )
    _update_text_block(
        notion,
        priority_bullets[2],
        f"Pautalia -> {snapshots[2].priority_summary}",
    )
    _update_text_block(
        notion,
        priority_bullets[3],
        "Eryze HQ -> keep HQ itself as the OS home so approvals, memory, and project visibility live in one shell.",
    )

    _update_text_block(notion, reference_heading, "📚 Reference Links")
    _archive_block(notion, str(reference_table["id"]))
    _append_children_after(
        notion,
        settings.eryze_hq_page_id,
        [
            _table(
                ["Resource", "Link"],
                [
                    [("Studio Dashboard", linked_pages["studio_dashboard"]), ("Open", linked_pages["studio_dashboard"])],
                    [("External Repos Dashboard", linked_pages["external_repos_dashboard"]), ("Open", linked_pages["external_repos_dashboard"])],
                    [("Projects Database", linked_pages["projects_database"]), ("Open", linked_pages["projects_database"])],
                    [("Tasks Database", linked_pages["tasks_database"]), ("Open", linked_pages["tasks_database"])],
                    [("Runs Database", linked_pages["runs_database"]), ("Open", linked_pages["runs_database"])],
                    [("Approvals Database", linked_pages["approvals_database"]), ("Open", linked_pages["approvals_database"])],
                    [("Memory Database", linked_pages["memory_database"]), ("Open", linked_pages["memory_database"])],
                    [("Decisions Database", linked_pages["decisions_database"]), ("Open", linked_pages["decisions_database"])],
                    [("HQ OS Project Page", linked_pages["hq_os_project"]), ("Open", linked_pages["hq_os_project"])],
                    [("HQ OS Task Page", linked_pages["hq_os_task"]), ("Open", linked_pages["hq_os_task"])],
                ],
            )
        ],
        after=str(reference_heading["id"]),
    )

    root_children = _list_block_children(notion, settings.eryze_hq_page_id)
    reference_divider = next(
        block
        for block in root_children
        if block.get("id") == reference_divider["id"]
    )
    first_child_page_index = _find_first_child_page_index(root_children)
    if first_child_page_index is None:
        raise RuntimeError("Eryze HQ root page has no child pages to preserve.")
    for block in root_children[root_children.index(reference_divider) + 1 : first_child_page_index]:
        if block.get("type") != "child_page":
            _archive_block(notion, str(block["id"]))

    top_snapshot = snapshots[0]
    _append_children_after(
        notion,
        settings.eryze_hq_page_id,
        [
            _heading(2, "📊 Operating Dashboard"),
            _paragraph(
                "This is the live cockpit for the operating system layer inside HQ."
            ),
            _callout(
                f"Live signal: {active_run_count} active runs, {pending_approval_count} pending approvals, last change {_utc_stamp(latest_change)}. "
                f"Top external focus: {top_snapshot.display_name}.",
                "📊",
            ),
            _heading(3, "In Progress"),
            _table(
                ["Task", "Run", "State", "Current Agent", "Last Change", "Summary"],
                _active_run_rows(recent_runs, last_change_by_run),
            ),
            _heading(3, "Approval Queue"),
            _table(
                ["Approval", "Run", "Status", "Action", "Requested", "Decided"],
                _approval_rows(recent_approvals),
            ),
            _heading(3, "Last Change"),
            _table(
                ["When", "Run", "Task", "Actor", "Change", "Detail"],
                [
                    _recent_change_row(event, runs_by_id)
                    for event in recent_events[:6]
                ]
                or [_empty_row(6, "No runtime changes yet")],
            ),
            _heading(3, "Agent Snapshot"),
            _table(
                ["Agent", "Current Signal", "Last Activity", "Open"],
                _agent_snapshot_rows(
                    planner_rows,
                    builder_rows,
                    tester_rows,
                    memory_rows,
                    linked_pages,
                ),
            ),
            _heading(3, "External Priority Queue"),
            _table(
                ["Project", "Priority", "Operator Focus", "Primary Blocker", "Open"],
                _hq_external_focus_rows(snapshots, page_links),
            ),
            _heading(2, "🗂️ HQ Workspace Pages"),
            _paragraph(
                "The pages below carry the broader studio, lab, portfolio, and project context. The OS-specific core pages follow immediately after Eryze Projects."
            ),
        ],
        after=str(reference_divider["id"]),
    )

    root_children = _list_block_children(notion, settings.eryze_hq_page_id)
    eryze_projects_block = next(
        (
            block
            for block in root_children
            if block.get("type") == "child_page" and _block_text(block) == "Eryze Projects"
        ),
        None,
    )
    if eryze_projects_block is None:
        raise RuntimeError("Eryze HQ root page is missing the Eryze Projects child page.")
    eryze_projects_index = root_children.index(eryze_projects_block)
    next_child_page_after_projects = next(
        (
            index
            for index in range(eryze_projects_index + 1, len(root_children))
            if root_children[index].get("type") == "child_page"
        ),
        len(root_children),
    )
    for block in root_children[eryze_projects_index + 1 : next_child_page_after_projects]:
        if block.get("type") != "child_page":
            _archive_block(notion, str(block["id"]))

    _append_children_after(
        notion,
        settings.eryze_hq_page_id,
        [
            _heading(2, "⚙️ OS Core Pages"),
            _paragraph(
                "These are the internal system pages that used to sit under the separate Eryze OS page. They now live directly in HQ because HQ is the OS home."
            ),
        ],
        after=str(eryze_projects_block["id"]),
    )

    notion.close()
    return HqPageSyncResult(
        sync_marker=sync_marker,
        hq_page_url=_notion_url(settings.eryze_hq_page_id),
        eryze_os_page_url=_notion_url(legacy_page_id),
        linked_pages={
            **linked_pages,
            **{f"core_page:{title}": url for title, url in moved_core_pages.items()},
        },
    )


def main() -> None:
    result = sync_external_projects(Settings())
    print("Synced external project status for:")
    for name in result.synced_projects:
        print(f"- {name}")


if __name__ == "__main__":
    main()
