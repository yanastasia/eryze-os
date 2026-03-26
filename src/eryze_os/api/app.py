from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs
from typing import Optional

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from eryze_os.api.schemas import (
    BootstrapResponse,
    DailySummaryRequest,
    DailySummaryResponse,
    DailySummaryResultResponse,
    ExternalProjectSyncResponse,
    ExternalProjectSyncResultResponse,
    HealthResponse,
    HqPageSyncResponse,
    HqPageSyncResultResponse,
    MissionApprovalResponse,
    MissionControlSnapshotResponse,
    MissionControlSnapshotResultResponse,
    MissionDailySummaryResponse,
    MissionEventResponse,
    MissionExternalProjectResponse,
    MissionHealthResponse,
    MissionProjectResponse,
    MissionRunResponse,
    MissionStatsResponse,
    MissionTaskResponse,
    PollResponse,
    RejectRequest,
    RunResponse,
    TaskIntakeRequest,
    TaskIntakeResponse,
    TaskIntakeResultResponse,
)
from eryze_os.config import Settings
from eryze_os.integrations.codex import CodexClient
from eryze_os.integrations.notion import NotionClient
from eryze_os.integrations.ollama import OllamaClient
from eryze_os.integrations.slack import SlackClient, verify_slack_signature
from eryze_os.logging_config import configure_logging
from eryze_os.runtime.models import ApprovalStatus
from eryze_os.runtime.orchestrator import OrchestratorService
from eryze_os.runtime.store import RuntimeStore
from eryze_os.services.external_projects import sync_external_projects, sync_hq_eryze_os_page
from eryze_os.services.mission_control import build_mission_control_snapshot
from eryze_os.services.operator_tools import create_task_intake, generate_daily_summary


def _build_interaction_state_blocks(
    title: str,
    approval_id: str,
    run_id: str,
    result_text: str,
) -> list[dict[str, object]]:
    return [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": title},
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Approval ID*\n`{approval_id}`"},
                {"type": "mrkdwn", "text": f"*Run ID*\n`{run_id}`"},
            ],
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Result*\n{result_text}",
            },
        },
    ]


def _complete_slack_action(
    service: OrchestratorService,
    notifier: object,
    action_id: str,
    approval_id: str,
    response_url: Optional[str],
) -> None:
    if action_id == "approve_approval":
        run = service.approve(approval_id)
        payload = {
            "replace_original": True,
            "text": f"Approved `{approval_id}`. Run `{run.run_id}` is now `{run.state.value}`.",
            "blocks": _build_interaction_state_blocks(
                title="EryzeOS approval applied",
                approval_id=approval_id,
                run_id=run.run_id,
                result_text=f"Patch applied and run moved to `{run.state.value}`.",
            ),
        }
    elif action_id == "reject_approval":
        run = service.reject(approval_id, "Rejected from Slack")
        payload = {
            "replace_original": True,
            "text": f"Rejected `{approval_id}`. Run `{run.run_id}` is now `{run.state.value}`.",
            "blocks": _build_interaction_state_blocks(
                title="EryzeOS approval rejected",
                approval_id=approval_id,
                run_id=run.run_id,
                result_text=f"Run moved to `{run.state.value}`.",
            ),
        }
    else:
        payload = {
            "replace_original": True,
            "text": f"Unknown Slack action for `{approval_id}`.",
        }
    if response_url and isinstance(notifier, SlackClient):
        notifier.post_response(response_url, payload)


def _slack_command_usage_payload() -> dict[str, object]:
    return {
        "response_type": "ephemeral",
        "text": "EryzeOS Slack command help",
        "blocks": [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "EryzeOS Slack commands"},
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        "Use one `/eryzeos` slash command with one of these forms:\n"
                        "• `/eryzeos summary`\n"
                        "• `/eryzeos summary 2026-03-25`\n"
                        "• `/eryzeos feedback Pautalia | Customer notes here`\n"
                        "• `/eryzeos feature KidsGo World | New feature idea here`\n"
                        "• `/eryzeos task Livrea | General work request here`"
                    ),
                },
            },
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": (
                            "`feedback` creates a ready-to-run fixing task. "
                            "`feature` captures a scoped feature request without auto-running it. "
                            "`task` captures general work and marks it ready to run."
                        ),
                    }
                ],
            },
        ],
    }


def _parse_slack_command_text(text: str) -> tuple[str, dict[str, object]]:
    stripped = text.strip()
    if not stripped:
        return ("help", {})
    command, _, remainder = stripped.partition(" ")
    action = command.lower()
    if action == "summary":
        remainder = remainder.strip()
        payload: dict[str, object] = {}
        if remainder:
            payload["summary_date"] = date.fromisoformat(remainder)
        return ("summary", payload)
    if action in {"feedback", "feature", "task"}:
        if "|" not in remainder:
            raise ValueError("Use `project | notes` after the command.")
        project_raw, notes_raw = remainder.split("|", 1)
        project = project_raw.strip()
        notes = notes_raw.strip()
        if not project or not notes:
            raise ValueError("Both project and notes are required.")
        payload = {"project": project, "notes": notes}
        if action == "feedback":
            payload["kind"] = "customer_feedback"
            payload["ready_for_run"] = True
        elif action == "feature":
            payload["kind"] = "feature_request"
            payload["ready_for_run"] = False
        else:
            payload["kind"] = "general"
            payload["ready_for_run"] = True
        return (action, payload)
    if action in {"help", "?"}:
        return ("help", {})
    raise ValueError(f"Unknown command `{action}`.")


def _daily_summary_blocks(result: DailySummaryResultResponse) -> list[dict[str, object]]:
    blocks: list[dict[str, object]] = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": result.headline},
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Completed runs*\n{result.completed_runs}"},
                {"type": "mrkdwn", "text": f"*Failed runs*\n{result.failed_runs}"},
                {"type": "mrkdwn", "text": f"*Approvals processed*\n{result.approvals_processed}"},
                {
                    "type": "mrkdwn",
                    "text": (
                        "*Awaiting feedback*\n"
                        + (", ".join(result.awaiting_feedback_projects) or "None")
                    ),
                },
            ],
        },
    ]
    for section, updates in result.agent_updates.items():
        bullet_lines = "\n".join(f"• {item}" for item in updates) if updates else "• No recorded activity."
        blocks.append(
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*{section}*\n{bullet_lines}"},
            }
        )
    return blocks


def _task_intake_blocks(result: TaskIntakeResultResponse) -> list[dict[str, object]]:
    readiness = "ready to run" if result.ready_for_run else "captured for review"
    return [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "EryzeOS task captured"},
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Project*\n{result.project_name}"},
                {"type": "mrkdwn", "text": f"*Kind*\n{result.kind}"},
                {"type": "mrkdwn", "text": f"*Stage*\n{result.stage}"},
                {"type": "mrkdwn", "text": f"*Status*\n{result.status}"},
            ],
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Task*\n<{result.task_page_url}|{result.title}>\n"
                    f"This task is {readiness} in `{result.workspace_path}`."
                ),
            },
        },
    ]


def _complete_slack_command(
    *,
    settings: Settings,
    notifier: object,
    response_url: Optional[str],
    text: str,
    requested_by: str,
) -> None:
    if not response_url or not isinstance(notifier, SlackClient):
        return
    try:
        action, payload = _parse_slack_command_text(text)
        if action == "help":
            notifier.post_response(response_url, _slack_command_usage_payload())
            return
        if action == "summary":
            summary_date = payload.get("summary_date")
            summary = generate_daily_summary(
                settings,
                target_date=summary_date if isinstance(summary_date, date) else None,
                post_to_slack=False,
            )
            response_payload = {
                "response_type": "ephemeral",
                "replace_original": False,
                "text": summary.headline,
                "blocks": _daily_summary_blocks(
                    DailySummaryResultResponse(
                        summary_date=summary.summary_date,
                        timezone_name=summary.timezone_name,
                        headline=summary.headline,
                        summary_markdown=summary.summary_markdown,
                        agent_updates=summary.agent_updates,
                        awaiting_feedback_projects=summary.awaiting_feedback_projects,
                        completed_runs=summary.completed_runs,
                        failed_runs=summary.failed_runs,
                        approvals_processed=summary.approvals_processed,
                        posted_to_slack=summary.posted_to_slack,
                    )
                ),
            }
            notifier.post_response(response_url, response_payload)
            return

        intake = create_task_intake(
            settings,
            project=str(payload["project"]),
            kind=str(payload["kind"]),
            notes=str(payload["notes"]),
            requested_by=requested_by or "Anastasia",
            ready_for_run=bool(payload["ready_for_run"]),
        )
        response_payload = {
            "response_type": "ephemeral",
            "replace_original": False,
            "text": f"Captured {intake.title}",
            "blocks": _task_intake_blocks(
                TaskIntakeResultResponse(
                    task_id=intake.task_id,
                    task_page_url=intake.task_page_url,
                    project_name=intake.project_name,
                    title=intake.title,
                    kind=intake.kind,
                    stage=intake.stage,
                    status=intake.status,
                    ready_for_run=intake.ready_for_run,
                    workspace_path=intake.workspace_path,
                )
            ),
        }
        notifier.post_response(response_url, response_payload)
    except Exception as exc:
        notifier.post_response(
            response_url,
            {
                "response_type": "ephemeral",
                "replace_original": False,
                "text": f"EryzeOS command failed: {exc}",
                "blocks": [
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": f"*EryzeOS command failed*\n{exc}",
                        },
                    }
                ],
            },
        )


def create_app(
    service: Optional[OrchestratorService] = None,
    settings: Optional[Settings] = None,
) -> FastAPI:
    configure_logging()
    resolved_settings = settings or Settings()
    resolved_settings.ensure_runtime_directories()
    startup_issues = resolved_settings.startup_issues()

    if service is None:
        store = RuntimeStore(resolved_settings.database_path)
        store.initialize()
        notion = NotionClient(
            token=resolved_settings.notion_token,
            notion_version=resolved_settings.notion_version,
            parent_page_id=resolved_settings.notion_parent_page_id,
        )
        planner = OllamaClient(resolved_settings.ollama_base_url)
        builder = CodexClient(
            codex_bin=resolved_settings.codex_bin,
            sandboxes_dir=resolved_settings.sandboxes_dir,
        )
        notifier = SlackClient(
            resolved_settings.slack_webhook_url
        )
        service = OrchestratorService(
            settings=resolved_settings,
            store=store,
            notion=notion,
            planner=planner,
            builder=builder,
            notifier=notifier,
        )
    elif not service.store.is_initialized():
        service.store.initialize()

    app = FastAPI(title=resolved_settings.app_name)
    app.state.service = service
    app.state.settings = resolved_settings
    app.state.startup_error = "; ".join(startup_issues) if startup_issues else None
    static_dir = Path(__file__).resolve().parents[1] / "web" / "static"
    app.mount("/assets", StaticFiles(directory=str(static_dir)), name="assets")

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        runtime_store_ready = False
        if hasattr(app.state.service, "store"):
            runtime_store_ready = app.state.service.store.is_initialized()
        return HealthResponse(
            status="ok",
            app_name=resolved_settings.app_name,
            runtime_database=str(resolved_settings.database_path),
            notion_parent_page_id=resolved_settings.notion_parent_page_id,
            runtime_store_ready=runtime_store_ready,
            orchestrator_ready=app.state.service is not None,
            startup_error=app.state.startup_error,
        )

    @app.get("/mission-control")
    def mission_control_page() -> FileResponse:
        return FileResponse(static_dir / "mission-control.html")

    @app.get("/api/mission-control/snapshot", response_model=MissionControlSnapshotResponse)
    def mission_control_snapshot() -> MissionControlSnapshotResponse:
        result = build_mission_control_snapshot(resolved_settings)
        return MissionControlSnapshotResponse(
            result=MissionControlSnapshotResultResponse(
                generated_at=result.generated_at,
                health=MissionHealthResponse(**result.health.__dict__),
                stats=MissionStatsResponse(**result.stats.__dict__),
                projects=[MissionProjectResponse(**item.__dict__) for item in result.projects],
                tasks=[MissionTaskResponse(**item.__dict__) for item in result.tasks],
                runs=[MissionRunResponse(**item.__dict__) for item in result.runs],
                approvals=[MissionApprovalResponse(**item.__dict__) for item in result.approvals],
                recent_events=[MissionEventResponse(**item.__dict__) for item in result.recent_events],
                external_projects=[
                    MissionExternalProjectResponse(**item.__dict__)
                    for item in result.external_projects
                ],
                daily_summary=MissionDailySummaryResponse(**result.daily_summary.__dict__),
                links=result.links,
            )
        )

    @app.post("/bootstrap/notion", response_model=BootstrapResponse)
    def bootstrap_notion() -> BootstrapResponse:
        return BootstrapResponse(result=app.state.service.bootstrap_notion())

    @app.post("/poll/once", response_model=PollResponse)
    def poll_once() -> PollResponse:
        return PollResponse(result=app.state.service.poll_once())

    @app.post("/sync/external-projects", response_model=ExternalProjectSyncResponse)
    def sync_external_projects_route() -> ExternalProjectSyncResponse:
        try:
            result = sync_external_projects(resolved_settings)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return ExternalProjectSyncResponse(
            result=ExternalProjectSyncResultResponse(
                sync_marker=result.sync_marker,
                doc_path=result.doc_path,
                synced_projects=result.synced_projects,
                project_pages=result.project_pages,
                task_pages=result.task_pages,
                memory_pages=result.memory_pages,
                decision_pages=result.decision_pages,
                dashboard_pages=result.dashboard_pages,
            )
        )

    @app.post("/sync/hq/eryze-os", response_model=HqPageSyncResponse)
    @app.post("/sync/hq/root", response_model=HqPageSyncResponse)
    def sync_hq_eryze_os_route() -> HqPageSyncResponse:
        try:
            result = sync_hq_eryze_os_page(resolved_settings)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return HqPageSyncResponse(
            result=HqPageSyncResultResponse(
                sync_marker=result.sync_marker,
                hq_page_url=result.hq_page_url,
                eryze_os_page_url=result.eryze_os_page_url,
                linked_pages=result.linked_pages,
            )
        )

    @app.post("/reports/daily-summary", response_model=DailySummaryResponse)
    def daily_summary_route(
        request: Optional[DailySummaryRequest] = None,
    ) -> DailySummaryResponse:
        payload = request or DailySummaryRequest()
        result = generate_daily_summary(
            resolved_settings,
            target_date=payload.summary_date,
            timezone_name=payload.timezone_name,
            post_to_slack=payload.post_to_slack,
        )
        return DailySummaryResponse(
            result=DailySummaryResultResponse(
                summary_date=result.summary_date,
                timezone_name=result.timezone_name,
                headline=result.headline,
                summary_markdown=result.summary_markdown,
                agent_updates=result.agent_updates,
                awaiting_feedback_projects=result.awaiting_feedback_projects,
                completed_runs=result.completed_runs,
                failed_runs=result.failed_runs,
                approvals_processed=result.approvals_processed,
                posted_to_slack=result.posted_to_slack,
            )
        )

    @app.post("/tasks/intake", response_model=TaskIntakeResponse)
    def task_intake_route(request: TaskIntakeRequest) -> TaskIntakeResponse:
        try:
            result = create_task_intake(
                resolved_settings,
                project=request.project,
                kind=request.kind,
                notes=request.notes,
                title=request.title,
                requested_by=request.requested_by,
                ready_for_run=request.ready_for_run,
                stage=request.stage,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return TaskIntakeResponse(
            result=TaskIntakeResultResponse(
                task_id=result.task_id,
                task_page_url=result.task_page_url,
                project_name=result.project_name,
                title=result.title,
                kind=result.kind,
                stage=result.stage,
                status=result.status,
                ready_for_run=result.ready_for_run,
                workspace_path=result.workspace_path,
            )
        )

    @app.post("/approvals/{approval_id}/resume", response_model=RunResponse)
    def approve(approval_id: str) -> RunResponse:
        return RunResponse(run=app.state.service.approve(approval_id))

    @app.post("/approvals/{approval_id}/reject", response_model=RunResponse)
    def reject(approval_id: str, request: RejectRequest) -> RunResponse:
        reason = request.reason or "Rejected by operator"
        return RunResponse(run=app.state.service.reject(approval_id, reason))

    @app.post("/runs/{run_id}/replay", response_model=RunResponse)
    def replay(run_id: str) -> RunResponse:
        return RunResponse(run=app.state.service.replay(run_id))

    @app.post("/slack/interactions")
    async def slack_interactions(request: Request, background_tasks: BackgroundTasks) -> JSONResponse:
        signing_secret = resolved_settings.slack_signing_secret
        if not signing_secret:
            return JSONResponse(
                status_code=503,
                content={"text": "Slack interactions are not configured on this environment."},
            )
        body = await request.body()
        if not verify_slack_signature(signing_secret, request.headers, body):
            raise HTTPException(status_code=401, detail="Invalid Slack signature")
        form_data = parse_qs(body.decode("utf-8"))
        payload_raw = form_data.get("payload", [None])[0]
        if payload_raw is None:
            raise HTTPException(status_code=400, detail="Missing Slack payload")
        try:
            payload = json.loads(payload_raw)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="Invalid Slack payload") from exc
        actions = payload.get("actions", [])
        if not actions:
            raise HTTPException(status_code=400, detail="Slack interaction missing actions")

        action = actions[0]
        action_id = str(action.get("action_id", ""))
        approval_id = str(action.get("value", "")).strip()
        response_url = payload.get("response_url")
        if not approval_id:
            raise HTTPException(status_code=400, detail="Slack interaction missing approval id")
        approval = app.state.service.store.get_approval_request(approval_id)
        if approval.status != ApprovalStatus.PENDING:
            return JSONResponse(
                content={
                    "replace_original": True,
                    "text": f"Approval `{approval_id}` is already {approval.status.value}.",
                    "blocks": _build_interaction_state_blocks(
                        title="EryzeOS approval already processed",
                        approval_id=approval_id,
                        run_id=approval.run_id,
                        result_text=f"This approval is already `{approval.status.value}`.",
                    ),
                }
            )

        if action_id not in {"approve_approval", "reject_approval"}:
            raise HTTPException(status_code=400, detail="Unknown Slack action")
        background_tasks.add_task(
            _complete_slack_action,
            app.state.service,
            app.state.service.notifier,
            action_id,
            approval_id,
            str(response_url) if response_url else None,
        )

        return JSONResponse(
            content={
                "replace_original": True,
                "text": f"Processing `{approval_id}`...",
                "blocks": _build_interaction_state_blocks(
                    title="EryzeOS processing approval",
                    approval_id=approval_id,
                    run_id=approval.run_id,
                    result_text="Your action was received. Applying it now.",
                ),
            }
        )

    @app.post("/slack/commands")
    async def slack_commands(request: Request, background_tasks: BackgroundTasks) -> JSONResponse:
        signing_secret = resolved_settings.slack_signing_secret
        if not signing_secret:
            return JSONResponse(
                status_code=503,
                content={"text": "Slack commands are not configured on this environment."},
            )
        body = await request.body()
        if not verify_slack_signature(signing_secret, request.headers, body):
            raise HTTPException(status_code=401, detail="Invalid Slack signature")

        form_data = parse_qs(body.decode("utf-8"))
        text = form_data.get("text", [""])[0]
        response_url = form_data.get("response_url", [None])[0]
        requested_by = form_data.get("user_name", ["Anastasia"])[0]

        try:
            action, _ = _parse_slack_command_text(text)
        except ValueError as exc:
            payload = _slack_command_usage_payload()
            payload["text"] = f"{exc} {payload['text']}"
            return JSONResponse(content=payload)

        if action == "help":
            return JSONResponse(content=_slack_command_usage_payload())

        background_tasks.add_task(
            _complete_slack_command,
            settings=resolved_settings,
            notifier=app.state.service.notifier,
            response_url=str(response_url) if response_url else None,
            text=text,
            requested_by=str(requested_by),
        )
        return JSONResponse(
            content={
                "response_type": "ephemeral",
                "text": "EryzeOS is processing your command...",
            }
        )

    return app
