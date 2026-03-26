from __future__ import annotations

import hashlib
import hmac
import json
import subprocess
import time
from urllib.parse import urlencode
import uuid
from datetime import datetime
from pathlib import Path
from shutil import copytree
from typing import Optional

from fastapi.testclient import TestClient

from eryze_os.api.app import create_app
from eryze_os.config import Settings
from eryze_os.runtime.models import (
    ApprovalRequest,
    ApprovalStatus,
    BootstrapResult,
    BuilderRequest,
    BuilderResult,
    BuilderSession,
    DecisionRecord,
    MemoryItem,
    MemorySummary,
    PlanResult,
    QAResult,
    RunRecord,
    RunState,
    TaskSpec,
)
from eryze_os.runtime.orchestrator import OrchestratorService
from eryze_os.runtime.store import RuntimeStore, utc_now


class FakeNotion:
    def __init__(self, task: TaskSpec) -> None:
        self.task = task
        self.status_updates: list[tuple[str, str]] = []
        self.run_pages: dict[str, RunRecord] = {}
        self.approvals: dict[str, str] = {}
        self.memory_pages: list[str] = []
        self.decision_pages: list[str] = []

    def bootstrap_workspace(
        self,
        existing_database_ids: dict[str, str],
        demo_project_name: str,
        demo_workspace_path: str,
        existing_project_page_id: Optional[str],
        existing_task_page_id: Optional[str],
    ) -> BootstrapResult:
        database_ids = {
            **existing_database_ids,
            "projects": "db-projects",
            "tasks": "db-tasks",
            "runs": "db-runs",
            "approvals": "db-approvals",
            "memory": "db-memory",
            "decisions": "db-decisions",
        }
        return BootstrapResult(
            database_ids=database_ids,
            seeded_project_page_id=existing_project_page_id or "project-demo",
            seeded_task_page_id=existing_task_page_id or self.task.task_id,
        )

    def query_ready_task(self, tasks_database_id: str) -> Optional[TaskSpec]:
        return self.task

    def update_task_status(self, task_page_id: str, status: str) -> None:
        self.status_updates.append((task_page_id, status))

    def update_project_last_run(self, project_page_id: str, run_id: str) -> None:
        self.status_updates.append((project_page_id, run_id))

    def upsert_run_page(
        self,
        database_id: str,
        existing_page_id: Optional[str],
        run: RunRecord,
    ) -> str:
        self.run_pages[run.run_id] = run
        return existing_page_id or f"run-page-{run.run_id}"

    def upsert_approval_page(
        self,
        database_id: str,
        existing_page_id: Optional[str],
        approval_id: str,
        run_id: str,
        action_type: str,
        payload_digest: str,
        status: str,
        artifact_refs: list[str],
        requested_at: datetime,
        decided_at: Optional[datetime],
    ) -> str:
        self.approvals[approval_id] = status
        return existing_page_id or f"approval-page-{approval_id}"

    def upsert_memory_page(
        self,
        database_id: str,
        existing_page_id: Optional[str],
        memory_item: MemoryItem,
    ) -> str:
        self.memory_pages.append(memory_item.memory_id)
        return existing_page_id or f"memory-page-{memory_item.memory_id}"

    def upsert_decision_page(
        self,
        database_id: str,
        existing_page_id: Optional[str],
        decision: DecisionRecord,
    ) -> str:
        self.decision_pages.append(decision.decision_id)
        return existing_page_id or f"decision-page-{decision.decision_id}"


class FakePlanner:
    def plan_task(self, task: TaskSpec) -> PlanResult:
        return PlanResult(
            summary="Plan created",
            execution_prompt="Update notes.txt with foundation content",
            checklist=task.acceptance_criteria,
        )

    def review_builder(
        self,
        task: TaskSpec,
        builder_request_allowed_paths: list[str],
        builder_result: BuilderResult,
        findings: list[str],
    ) -> QAResult:
        return QAResult(
            passed=len(findings) == 0,
            summary="QA passed" if not findings else "QA failed",
            findings=findings,
        )

    def summarize_run(self, run: RunRecord) -> MemorySummary:
        return MemorySummary(
            memory_item=MemoryItem(
                memory_id=f"mem-{uuid.uuid4().hex}",
                run_id=run.run_id,
                title=run.task_payload.title,
                scope="Project",
                content=run.summary,
                review_date=utc_now(),
                source_run=run.run_id,
            ),
            decision=None,
        )


class FakeNotifier:
    def __init__(self) -> None:
        self.messages: list[str] = []
        self.blocks_payloads: list[list[dict[str, object]] | None] = []

    def notify(self, text: str, blocks: Optional[list[dict[str, object]]] = None) -> None:
        self.messages.append(text)
        self.blocks_payloads.append(blocks)


class FakeBuilder:
    def __init__(self) -> None:
        self.last_result: Optional[BuilderResult] = None

    def run_builder(self, request: BuilderRequest, run_artifacts_dir: Path) -> BuilderResult:
        workspace = Path(request.workspace_path)
        sandbox_workspace = run_artifacts_dir / "sandbox"
        copytree(workspace, sandbox_workspace)
        target = sandbox_workspace / "notes.txt"
        target.write_text("hello\nupdated\n", encoding="utf-8")

        patch_path = run_artifacts_dir / "builder.patch"
        diff_result = subprocess.run(
            ["git", "diff", "--binary", "HEAD"],
            cwd=sandbox_workspace,
            check=True,
            capture_output=True,
            text=True,
        )
        patch_path.write_text(diff_result.stdout, encoding="utf-8")
        transcript_path = run_artifacts_dir / "codex-transcript.jsonl"
        transcript_path.write_text("{}", encoding="utf-8")
        result = BuilderResult(
            last_message="Updated notes.txt",
            transcript_path=str(transcript_path),
            patch_path=str(patch_path),
            changed_files=["notes.txt"],
            risk_flags=[],
        )
        self.last_result = result
        return result

    def builder_run_active(self, run_artifacts_dir: Path) -> bool:
        return False

    def recover_builder(self, run_artifacts_dir: Path) -> Optional[BuilderResult]:
        return None

    def apply_patch(self, workspace_path: str, patch_path: str) -> None:
        subprocess.run(
            ["git", "apply", "--reject", "--whitespace=nowarn", patch_path],
            cwd=workspace_path,
            check=True,
            capture_output=True,
            text=True,
        )

    def payload_digest(self, patch_path: str, target_workspace: str, action_type: str) -> str:
        from eryze_os.integrations.codex import CodexClient

        return CodexClient.payload_digest(patch_path, target_workspace, action_type)


class RecoverableBuilder(FakeBuilder):
    def seed_interrupted_run(self, request: BuilderRequest, run_artifacts_dir: Path) -> None:
        workspace = Path(request.workspace_path)
        sandbox_root = run_artifacts_dir / "sandbox"
        sandbox_workspace = sandbox_root / "workspace"
        copytree(workspace, sandbox_workspace)
        target = sandbox_workspace / "notes.txt"
        target.write_text("hello\nupdated\n", encoding="utf-8")

        run_artifacts_dir.mkdir(parents=True, exist_ok=True)
        session = BuilderSession(
            sandbox_root=str(sandbox_root),
            sandbox_workspace=str(sandbox_workspace),
            transcript_path=str(run_artifacts_dir / "codex-transcript.jsonl"),
            last_message_path=str(run_artifacts_dir / "codex-last-message.txt"),
            patch_path=str(run_artifacts_dir / "builder.patch"),
            workspace_path=str(workspace),
            prompt=request.task_prompt,
        )
        session_path = run_artifacts_dir / "builder-session.json"
        session_path.write_text(session.model_dump_json(indent=2), encoding="utf-8")

    def recover_builder(self, run_artifacts_dir: Path) -> Optional[BuilderResult]:
        session_path = run_artifacts_dir / "builder-session.json"
        if not session_path.exists():
            return None
        session = BuilderSession.model_validate_json(session_path.read_text(encoding="utf-8"))
        workspace = Path(session.sandbox_workspace)
        patch_path = Path(session.patch_path)
        transcript_path = Path(session.transcript_path)
        last_message_path = Path(session.last_message_path)

        diff_result = subprocess.run(
            ["git", "diff", "--binary", "HEAD"],
            cwd=workspace,
            check=True,
            capture_output=True,
            text=True,
        )
        patch_path.write_text(diff_result.stdout, encoding="utf-8")
        transcript_path.write_text("{\"event\":\"recovered\"}\n", encoding="utf-8")
        last_message_path.write_text("Recovered notes.txt update", encoding="utf-8")
        result = BuilderResult(
            last_message="Recovered notes.txt update",
            transcript_path=str(transcript_path),
            patch_path=str(patch_path),
            changed_files=["notes.txt"],
            risk_flags=["recovered_session"],
        )
        self.last_result = result
        return result


def make_settings(tmp_path: Path, workspace: Path) -> Settings:
    codex_bin = tmp_path / "codex"
    codex_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    return Settings.model_validate(
        {
            "notion_token": "test-token",
            "notion_parent_page_id": "32e8ff2c0c2b802daa25d05b989b0d74",
            "codex_bin": codex_bin,
            "runtime_dir": tmp_path / ".eryzeos",
            "demo_workspace_path": workspace,
        }
    )


def bootstrap_service(tmp_path: Path) -> tuple[OrchestratorService, FakeNotion, RuntimeStore]:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    subprocess.run(["git", "init"], cwd=workspace, check=True, capture_output=True, text=True)
    (workspace / "notes.txt").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "add", "notes.txt"], cwd=workspace, check=True, capture_output=True, text=True)
    subprocess.run(
        ["git", "config", "user.email", "test@eryze.local"],
        cwd=workspace,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test User"],
        cwd=workspace,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "commit", "-m", "chore: baseline"],
        cwd=workspace,
        check=True,
        capture_output=True,
        text=True,
    )

    task = TaskSpec(
        task_id="task-demo",
        project_id="project-demo",
        title="Demo task",
        goal="Update notes.txt",
        type="Build",
        constraints=[],
        acceptance_criteria=["notes.txt includes updated"],
        workspace_path=str(workspace),
        approval_policy="Patch Apply",
    )
    settings = make_settings(tmp_path, workspace)
    settings.ensure_runtime_directories()
    store = RuntimeStore(settings.database_path)
    store.initialize()
    notion = FakeNotion(task)
    service = OrchestratorService(
        settings=settings,
        store=store,
        notion=notion,
        planner=FakePlanner(),
        builder=FakeBuilder(),
        notifier=FakeNotifier(),
    )
    service.bootstrap_notion()
    return service, notion, store


def test_bootstrap_records_database_ids(tmp_path: Path) -> None:
    service, _, store = bootstrap_service(tmp_path)

    _ = service.bootstrap_notion()

    assert store.get_notion_resource("database:tasks") is not None
    assert store.get_notion_resource("page:project:demo") is not None


def test_poll_once_does_not_duplicate_runs(tmp_path: Path) -> None:
    service, _, store = bootstrap_service(tmp_path)

    first = service.poll_once()
    second = service.poll_once()

    assert first.status == "awaiting_approval"
    assert second.status == "already_claimed"
    assert first.run_id is not None
    assert store.get_run(first.run_id).state.value == "awaiting_approval"


def test_reject_keeps_workspace_unchanged(tmp_path: Path) -> None:
    service, _, _ = bootstrap_service(tmp_path)
    workspace = Path(service.settings.demo_workspace_path)
    before = (workspace / "notes.txt").read_text(encoding="utf-8")
    poll = service.poll_once()

    assert poll.approval_id is not None
    service.reject(poll.approval_id, "No thanks")

    after = (workspace / "notes.txt").read_text(encoding="utf-8")
    assert before == after


def test_digest_mismatch_blocks_apply(tmp_path: Path) -> None:
    service, _, store = bootstrap_service(tmp_path)
    workspace = Path(service.settings.demo_workspace_path)
    poll = service.poll_once()

    assert poll.approval_id is not None
    approval = store.get_approval_request(poll.approval_id)
    Path(approval.patch_path).write_text("tampered", encoding="utf-8")

    run = service.approve(poll.approval_id)

    assert run.state.value == "failed"
    assert "updated" not in (workspace / "notes.txt").read_text(encoding="utf-8")


def test_poll_once_recovers_interrupted_build_run(tmp_path: Path) -> None:
    service, notion, store = bootstrap_service(tmp_path)
    recoverable_builder = RecoverableBuilder()
    service.builder = recoverable_builder
    task = notion.task

    run = store.create_run(task)
    store.transition_run(
        run.run_id,
        RunState.PLANNING,
        "planner",
        "llama3.2:latest",
        "Planned",
    )
    run = store.transition_run(
        run.run_id,
        RunState.BUILDING,
        "builder",
        "local-codex",
        "Executing Codex builder",
    )
    builder_request = BuilderRequest(
        workspace_path=task.workspace_path,
        task_prompt=task.goal,
        constraints=task.constraints,
        acceptance_criteria=task.acceptance_criteria,
        allowed_paths=["."],
    )
    recoverable_builder.seed_interrupted_run(
        builder_request,
        service.settings.artifacts_dir / run.run_id,
    )

    poll = service.poll_once()

    assert poll.status == "awaiting_approval"
    assert poll.run_id == run.run_id
    assert poll.approval_id is not None
    recovered_run = store.get_run(run.run_id)
    assert recovered_run.state == RunState.AWAITING_APPROVAL


def test_poll_once_sends_descriptive_slack_approval(tmp_path: Path) -> None:
    service, _, _ = bootstrap_service(tmp_path)
    notifier = service.notifier

    poll = service.poll_once()

    assert poll.approval_id is not None
    assert isinstance(notifier, FakeNotifier)
    blocks = notifier.blocks_payloads[-1]
    assert blocks is not None
    serialized = json.dumps(blocks)
    assert poll.approval_id in serialized
    assert "Changed files" in serialized
    assert "notes.txt" in serialized
    assert "Acceptance criteria" in serialized


def test_slack_interaction_approves_pending_request(tmp_path: Path) -> None:
    service, _, store = bootstrap_service(tmp_path)
    settings = service.settings.model_copy(update={"slack_signing_secret": "slack-secret"})
    app = create_app(service=service, settings=settings)
    client = TestClient(app)
    poll = service.poll_once()

    assert poll.approval_id is not None
    payload = {
        "type": "block_actions",
        "actions": [
            {
                "action_id": "approve_approval",
                "value": poll.approval_id,
            }
        ],
    }
    body = urlencode({"payload": json.dumps(payload)})
    timestamp = str(int(time.time()))
    signature = "v0=" + hmac.new(
        b"slack-secret",
        f"v0:{timestamp}:{body}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    response = client.post(
        "/slack/interactions",
        content=body.encode("utf-8"),
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Slack-Request-Timestamp": timestamp,
            "X-Slack-Signature": signature,
        },
    )

    assert response.status_code == 200
    assert store.get_approval_request(poll.approval_id).status == ApprovalStatus.APPROVED
    response_payload = response.json()
    assert response_payload["replace_original"] is True
    assert "processing approval" in json.dumps(response_payload).lower()
