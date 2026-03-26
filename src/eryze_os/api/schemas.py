from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field

from eryze_os.runtime.models import BootstrapResult, PollResult, RunRecord


class HealthResponse(BaseModel):
    status: str
    app_name: str
    runtime_database: str
    notion_parent_page_id: str
    runtime_store_ready: bool
    orchestrator_ready: bool
    startup_error: Optional[str] = None


class BootstrapResponse(BaseModel):
    result: BootstrapResult


class PollResponse(BaseModel):
    result: PollResult


class ExternalProjectSyncResultResponse(BaseModel):
    sync_marker: str
    doc_path: str
    synced_projects: list[str]
    project_pages: dict[str, str]
    task_pages: dict[str, str]
    memory_pages: dict[str, str]
    decision_pages: dict[str, str]
    dashboard_pages: dict[str, str]


class ExternalProjectSyncResponse(BaseModel):
    result: ExternalProjectSyncResultResponse


class HqPageSyncResultResponse(BaseModel):
    sync_marker: str
    hq_page_url: str
    eryze_os_page_url: str
    linked_pages: dict[str, str]


class HqPageSyncResponse(BaseModel):
    result: HqPageSyncResultResponse


class RunResponse(BaseModel):
    run: RunRecord


class RejectRequest(BaseModel):
    reason: Optional[str] = "Rejected by operator"


class DailySummaryRequest(BaseModel):
    summary_date: Optional[date] = None
    timezone_name: str = "Europe/Sofia"
    post_to_slack: bool = False


class DailySummaryResultResponse(BaseModel):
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


class DailySummaryResponse(BaseModel):
    result: DailySummaryResultResponse


class TaskIntakeRequest(BaseModel):
    project: str = Field(min_length=1)
    kind: Literal["customer_feedback", "feature_request", "general"] = "general"
    notes: str = Field(min_length=1)
    title: Optional[str] = None
    requested_by: str = "Anastasia"
    ready_for_run: bool = False
    stage: Optional[str] = None


class TaskIntakeResultResponse(BaseModel):
    task_id: str
    task_page_url: str
    project_name: str
    title: str
    kind: str
    stage: str
    status: str
    ready_for_run: bool
    workspace_path: str


class TaskIntakeResponse(BaseModel):
    result: TaskIntakeResultResponse


class MissionHealthResponse(BaseModel):
    app_name: str
    startup_error: Optional[str]
    runtime_database: str
    runtime_store_ready: bool
    notion_connected: bool
    notion_error: Optional[str]


class MissionStatsResponse(BaseModel):
    active_runs: int
    pending_approvals: int
    ready_tasks: int
    blocked_tasks: int
    awaiting_feedback_projects: int


class MissionProjectResponse(BaseModel):
    page_id: str
    page_url: str
    name: str
    status: str
    stage: str
    awaiting_feedback: bool
    objective: str


class MissionTaskResponse(BaseModel):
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


class MissionRunResponse(BaseModel):
    run_id: str
    task_title: str
    state: str
    agent: str
    model: str
    started_at: str
    finished_at: Optional[str]
    summary: str


class MissionApprovalResponse(BaseModel):
    approval_id: str
    run_id: str
    status: str
    action_type: str
    requested_at: str
    decided_at: Optional[str]
    target_workspace: str


class MissionEventResponse(BaseModel):
    created_at: str
    run_id: str
    task_title: str
    agent: str
    event_type: str
    summary: str


class MissionExternalProjectResponse(BaseModel):
    name: str
    slug: str
    priority: str
    stage: str
    awaiting_feedback: bool
    summary: str
    blocker: str
    next_action: str


class MissionDailySummaryResponse(BaseModel):
    summary_date: str
    headline: str
    summary_markdown: str
    agent_updates: dict[str, list[str]]
    awaiting_feedback_projects: list[str]


class MissionControlSnapshotResultResponse(BaseModel):
    generated_at: str
    health: MissionHealthResponse
    stats: MissionStatsResponse
    projects: list[MissionProjectResponse]
    tasks: list[MissionTaskResponse]
    runs: list[MissionRunResponse]
    approvals: list[MissionApprovalResponse]
    recent_events: list[MissionEventResponse]
    external_projects: list[MissionExternalProjectResponse]
    daily_summary: MissionDailySummaryResponse
    links: dict[str, str]


class MissionControlSnapshotResponse(BaseModel):
    result: MissionControlSnapshotResultResponse
