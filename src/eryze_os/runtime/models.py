from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field


class RunState(str, Enum):
    QUEUED = "queued"
    PLANNING = "planning"
    BUILDING = "building"
    QA = "qa"
    AWAITING_APPROVAL = "awaiting_approval"
    APPLYING = "applying"
    COMPLETED = "completed"
    FAILED = "failed"


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class TaskSpec(BaseModel):
    task_id: str
    project_id: str
    title: str
    goal: str
    type: str
    constraints: List[str] = Field(default_factory=list)
    acceptance_criteria: List[str] = Field(default_factory=list)
    workspace_path: str
    approval_policy: str


class RunRecord(BaseModel):
    run_id: str
    task_id: str
    project_id: str
    agent: str
    model: str
    state: RunState
    summary: str
    artifact_refs: List[str] = Field(default_factory=list)
    task_payload: TaskSpec
    started_at: datetime
    finished_at: Optional[datetime] = None
    last_error: Optional[str] = None


class RunEvent(BaseModel):
    event_id: str
    run_id: str
    event_type: str
    payload: str
    created_at: datetime


class ApprovalRequest(BaseModel):
    approval_id: str
    run_id: str
    action_type: str
    payload_digest: str
    artifact_refs: List[str] = Field(default_factory=list)
    status: ApprovalStatus
    requested_at: datetime
    decided_at: Optional[datetime] = None
    decision_reason: Optional[str] = None
    target_workspace: str
    patch_path: str


class MemoryItem(BaseModel):
    memory_id: str
    run_id: str
    title: str
    scope: str
    content: str
    review_date: datetime
    source_run: str


class DecisionRecord(BaseModel):
    decision_id: str
    title: str
    reason: str
    impact: str
    reversible: bool
    linked_run: str


class BuilderRequest(BaseModel):
    workspace_path: str
    task_prompt: str
    constraints: List[str] = Field(default_factory=list)
    acceptance_criteria: List[str] = Field(default_factory=list)
    allowed_paths: List[str] = Field(default_factory=list)


class BuilderSession(BaseModel):
    sandbox_root: str
    sandbox_workspace: str
    transcript_path: str
    last_message_path: str
    patch_path: str
    workspace_path: str
    prompt: str


class BuilderResult(BaseModel):
    last_message: str
    transcript_path: str
    patch_path: str
    changed_files: List[str] = Field(default_factory=list)
    risk_flags: List[str] = Field(default_factory=list)


class PlanResult(BaseModel):
    summary: str
    execution_prompt: str
    checklist: List[str] = Field(default_factory=list)


class QAResult(BaseModel):
    passed: bool
    summary: str
    findings: List[str] = Field(default_factory=list)


class MemorySummary(BaseModel):
    memory_item: MemoryItem
    decision: Optional[DecisionRecord] = None


class NotionRegistryEntry(BaseModel):
    registry_key: str
    entity_type: str
    notion_id: str
    metadata: dict[str, str] = Field(default_factory=dict)


class BootstrapResult(BaseModel):
    database_ids: dict[str, str]
    seeded_project_page_id: str
    seeded_task_page_id: str


class PollResult(BaseModel):
    status: str
    run_id: Optional[str] = None
    task_id: Optional[str] = None
    approval_id: Optional[str] = None
    summary: Optional[str] = None
