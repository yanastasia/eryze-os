from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Protocol

from eryze_os.config import Settings
from eryze_os.runtime.models import (
    ApprovalRequest,
    ApprovalStatus,
    BootstrapResult,
    BuilderRequest,
    BuilderResult,
    DecisionRecord,
    MemoryItem,
    MemorySummary,
    PlanResult,
    PollResult,
    QAResult,
    RunRecord,
    RunState,
    TaskSpec,
)
from eryze_os.runtime.store import RuntimeStore


logger = logging.getLogger(__name__)


class NotionGateway(Protocol):
    def bootstrap_workspace(
        self,
        existing_database_ids: dict[str, str],
        demo_project_name: str,
        demo_workspace_path: str,
        existing_project_page_id: Optional[str],
        existing_task_page_id: Optional[str],
    ) -> BootstrapResult:
        ...

    def query_ready_task(self, tasks_database_id: str) -> Optional[TaskSpec]:
        ...

    def update_task_status(self, task_page_id: str, status: str) -> None:
        ...

    def update_project_last_run(self, project_page_id: str, run_id: str) -> None:
        ...

    def upsert_run_page(
        self,
        database_id: str,
        existing_page_id: Optional[str],
        run: RunRecord,
    ) -> str:
        ...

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
        ...

    def upsert_memory_page(
        self,
        database_id: str,
        existing_page_id: Optional[str],
        memory_item: MemoryItem,
    ) -> str:
        ...

    def upsert_decision_page(
        self,
        database_id: str,
        existing_page_id: Optional[str],
        decision: DecisionRecord,
    ) -> str:
        ...


class PlannerGateway(Protocol):
    def plan_task(self, task: TaskSpec) -> PlanResult:
        ...

    def review_builder(
        self,
        task: TaskSpec,
        builder_request_allowed_paths: list[str],
        builder_result: BuilderResult,
        findings: list[str],
    ) -> QAResult:
        ...

    def summarize_run(self, run: RunRecord) -> MemorySummary:
        ...


class BuilderGateway(Protocol):
    def run_builder(self, request: BuilderRequest, run_artifacts_dir: Path) -> BuilderResult:
        ...

    def builder_run_active(self, run_artifacts_dir: Path) -> bool:
        ...

    def recover_builder(self, run_artifacts_dir: Path) -> Optional[BuilderResult]:
        ...

    def apply_patch(self, workspace_path: str, patch_path: str) -> None:
        ...

    def payload_digest(self, patch_path: str, target_workspace: str, action_type: str) -> str:
        ...


class NotifierGateway(Protocol):
    def notify(self, text: str, blocks: Optional[list[dict[str, object]]] = None) -> None:
        ...


class OrchestratorService:
    def __init__(
        self,
        settings: Settings,
        store: RuntimeStore,
        notion: NotionGateway,
        planner: PlannerGateway,
        builder: BuilderGateway,
        notifier: NotifierGateway,
    ) -> None:
        self.settings = settings
        self.store = store
        self.notion = notion
        self.planner = planner
        self.builder = builder
        self.notifier = notifier

    def bootstrap_notion(self) -> BootstrapResult:
        existing_database_ids = {
            key: entry.notion_id
            for key in ("projects", "tasks", "runs", "approvals", "memory", "decisions")
            if (entry := self.store.get_notion_resource(f"database:{key}")) is not None
        }
        result = self.notion.bootstrap_workspace(
            existing_database_ids=existing_database_ids,
            demo_project_name=self.settings.demo_project_name,
            demo_workspace_path=str(self.settings.demo_workspace_path),
            existing_project_page_id=(
                project_entry.notion_id
                if (project_entry := self.store.get_notion_resource("page:project:demo")) is not None
                else None
            ),
            existing_task_page_id=(
                task_entry.notion_id
                if (task_entry := self.store.get_notion_resource("page:task:demo")) is not None
                else None
            ),
        )
        for key, value in result.database_ids.items():
            self.store.register_notion_resource(
                registry_key=f"database:{key}",
                entity_type="database",
                notion_id=value,
            )
        self.store.register_notion_resource(
            registry_key="page:project:demo",
            entity_type="project",
            notion_id=result.seeded_project_page_id,
        )
        self.store.register_notion_resource(
            registry_key="page:task:demo",
            entity_type="task",
            notion_id=result.seeded_task_page_id,
        )
        return result

    def poll_once(self) -> PollResult:
        tasks_database = self._require_database("tasks")
        task = self.notion.query_ready_task(tasks_database)
        if task is None:
            return PollResult(status="idle", summary="No ready tasks found")
        existing_run = self.store.get_active_run_by_task(task.task_id)
        if existing_run is not None:
            if existing_run.state == RunState.BUILDING:
                recovered = self._recover_building_run(task, existing_run)
                if recovered is not None:
                    return recovered
            return PollResult(
                status="already_claimed",
                run_id=existing_run.run_id,
                task_id=task.task_id,
                summary="Task already has a run",
            )

        self.notion.update_task_status(task.task_id, "Doing")
        run = self.store.create_run(task)
        self._project_run(run)

        plan = self.planner.plan_task(task)
        run = self.store.transition_run(
            run.run_id,
            RunState.PLANNING,
            "planner",
            "llama3.2:latest",
            str(plan.summary),
        )
        self._project_run(run)

        builder_request = self._build_builder_request(task, str(plan.execution_prompt))
        run = self.store.transition_run(
            run.run_id,
            RunState.BUILDING,
            "builder",
            "local-codex",
            "Executing Codex builder",
        )
        self._project_run(run)

        run_artifacts_dir = self.settings.artifacts_dir / run.run_id
        try:
            builder_result = self.builder.run_builder(builder_request, run_artifacts_dir)
        except Exception as exc:
            run = self.store.transition_run(
                run.run_id,
                RunState.FAILED,
                "builder",
                "local-codex",
                "Builder execution failed",
                artifact_refs=[],
                last_error=str(exc),
            )
            self._project_run(run)
            self.notion.update_task_status(task.task_id, "Blocked")
            self.notifier.notify(f"EryzeOS builder failed for {run.run_id}: {exc}")
            return PollResult(
                status="builder_failed",
                run_id=run.run_id,
                task_id=task.task_id,
                summary=str(exc),
            )
        return self._finalize_builder_result(
            task=task,
            run=run,
            builder_request=builder_request,
            builder_result=builder_result,
            qa_summary="Evaluating builder output",
            approval_summary="Awaiting approval to apply patch",
        )

    def approve(self, approval_id: str) -> RunRecord:
        approval = self.store.get_approval_request(approval_id)
        run = self.store.get_run(approval.run_id)
        current_digest = self.builder.payload_digest(
            approval.patch_path,
            approval.target_workspace,
            approval.action_type,
        )
        if current_digest != approval.payload_digest:
            self.store.decide_approval(
                approval_id,
                ApprovalStatus.REJECTED,
                "Digest mismatch detected before apply",
            )
            run = self.store.transition_run(
                run.run_id,
                RunState.FAILED,
                "builder",
                "local-codex",
                "Digest mismatch blocked patch application",
                artifact_refs=run.artifact_refs,
                last_error="Digest mismatch",
            )
            self._project_run(run)
            self._project_approval(self.store.get_approval_request(approval_id))
            self.notion.update_task_status(run.task_payload.task_id, "Blocked")
            return run

        self.store.decide_approval(approval_id, ApprovalStatus.APPROVED, "Approved via API")
        self._project_approval(self.store.get_approval_request(approval_id))
        run = self.store.transition_run(
            run.run_id,
            RunState.APPLYING,
            "builder",
            "local-codex",
            "Applying approved patch",
            artifact_refs=run.artifact_refs,
        )
        self._project_run(run)
        self.builder.apply_patch(approval.target_workspace, approval.patch_path)

        run = self.store.transition_run(
            run.run_id,
            RunState.COMPLETED,
            "memory",
            "mistral:latest",
            "Run completed and patch applied",
            artifact_refs=run.artifact_refs,
        )
        self._project_run(run)
        self.notion.update_task_status(run.task_payload.task_id, "Done")
        self.notion.update_project_last_run(run.project_id, run.run_id)

        memory_summary = self.planner.summarize_run(run)
        memory_item = memory_summary.memory_item
        decision = memory_summary.decision
        self.store.add_memory_item(memory_item, decision)
        self._project_memory(memory_item)
        if decision is not None:
            self._project_decision(decision)

        self.notifier.notify(f"EryzeOS run completed: {run.run_id}")
        return run

    def reject(self, approval_id: str, reason: str) -> RunRecord:
        approval = self.store.decide_approval(approval_id, ApprovalStatus.REJECTED, reason)
        run = self.store.transition_run(
            approval.run_id,
            RunState.FAILED,
            "builder",
            "local-codex",
            "Approval rejected",
            last_error=reason,
        )
        self._project_run(run)
        self._project_approval(approval)
        self.notion.update_task_status(run.task_payload.task_id, "Blocked")
        self.notifier.notify(f"EryzeOS approval rejected for {run.run_id}: {reason}")
        return run

    def replay(self, run_id: str) -> RunRecord:
        return self.store.replay_run(run_id)

    def _recover_building_run(self, task: TaskSpec, run: RunRecord) -> Optional[PollResult]:
        run_artifacts_dir = self.settings.artifacts_dir / run.run_id
        if self.builder.builder_run_active(run_artifacts_dir):
            return None
        builder_result = self.builder.recover_builder(run_artifacts_dir)
        if builder_result is None:
            failed_run = self.store.transition_run(
                run.run_id,
                RunState.FAILED,
                "builder",
                "local-codex",
                "Builder interrupted before recoverable artifacts were persisted",
                artifact_refs=run.artifact_refs,
                last_error="No active builder process or recoverable sandbox artifacts found",
            )
            self._project_run(failed_run)
            self.notion.update_task_status(task.task_id, "Blocked")
            self.notifier.notify(f"EryzeOS builder failed for {run.run_id}: unrecoverable interruption")
            return PollResult(
                status="builder_failed",
                run_id=failed_run.run_id,
                task_id=task.task_id,
                summary=failed_run.summary,
            )
        self.store.append_event(
            run.run_id,
            "builder_recovered",
            {
                "artifact_refs": [builder_result.transcript_path, builder_result.patch_path],
                "changed_files": builder_result.changed_files,
                "risk_flags": builder_result.risk_flags,
            },
        )
        return self._finalize_builder_result(
            task=task,
            run=run,
            builder_request=self._build_builder_request(task, task.goal),
            builder_result=builder_result,
            qa_summary="Evaluating recovered builder output",
            approval_summary="Awaiting approval to apply recovered patch",
        )

    def _build_builder_request(self, task: TaskSpec, execution_prompt: str) -> BuilderRequest:
        return BuilderRequest(
            workspace_path=task.workspace_path,
            task_prompt=execution_prompt,
            constraints=task.constraints,
            acceptance_criteria=task.acceptance_criteria,
            allowed_paths=self._allowed_paths_for_task(task),
        )

    def _finalize_builder_result(
        self,
        task: TaskSpec,
        run: RunRecord,
        builder_request: BuilderRequest,
        builder_result: BuilderResult,
        qa_summary: str,
        approval_summary: str,
    ) -> PollResult:
        artifact_refs = [builder_result.transcript_path, builder_result.patch_path]
        run = self.store.transition_run(
            run.run_id,
            RunState.QA,
            "qa",
            "llama3.2:latest",
            qa_summary,
            artifact_refs=artifact_refs,
        )
        self._project_run(run)

        qa_result = self._run_qa(task, builder_request, builder_result)
        if not qa_result.passed:
            run = self.store.transition_run(
                run.run_id,
                RunState.FAILED,
                "qa",
                "llama3.2:latest",
                qa_result.summary,
                artifact_refs=artifact_refs,
                last_error="\n".join(qa_result.findings),
            )
            self._project_run(run)
            self.notion.update_task_status(task.task_id, "Blocked")
            self.notifier.notify(f"EryzeOS QA failed for {run.run_id}: {qa_result.summary}")
            return PollResult(
                status="qa_failed",
                run_id=run.run_id,
                task_id=task.task_id,
                summary=qa_result.summary,
            )

        payload_digest = self.builder.payload_digest(
            builder_result.patch_path,
            task.workspace_path,
            "patch_apply",
        )
        approval = self.store.create_approval_request(
            run_id=run.run_id,
            action_type="patch_apply",
            payload_digest=payload_digest,
            artifact_refs=artifact_refs,
            target_workspace=task.workspace_path,
            patch_path=builder_result.patch_path,
        )
        run = self.store.transition_run(
            run.run_id,
            RunState.AWAITING_APPROVAL,
            "builder",
            "local-codex",
            approval_summary,
            artifact_refs=artifact_refs,
        )
        self._project_run(run)
        self._project_approval(approval)
        self.notion.update_task_status(task.task_id, "Review")
        self.notifier.notify(
            f"EryzeOS approval requested for {run.run_id} ({approval.approval_id})",
            blocks=self._build_approval_blocks(task, run, approval, builder_result),
        )
        return PollResult(
            status="awaiting_approval",
            run_id=run.run_id,
            task_id=task.task_id,
            approval_id=approval.approval_id,
            summary=run.summary,
        )

    def _run_qa(
        self,
        task: TaskSpec,
        builder_request: BuilderRequest,
        builder_result: BuilderResult,
    ) -> QAResult:
        findings: list[str] = []
        patch_path = Path(builder_result.patch_path)
        if not patch_path.exists() or patch_path.stat().st_size == 0:
            findings.append("Builder produced an empty patch")
        if not builder_result.changed_files:
            findings.append("Builder did not change any files")
        allowed_prefixes = builder_request.allowed_paths or ["."]
        for changed_file in builder_result.changed_files:
            if not any(
                changed_file == prefix or changed_file.startswith(f"{prefix.rstrip('/')}/")
                or prefix == "."
                for prefix in allowed_prefixes
            ):
                findings.append(f"Changed file outside allowed paths: {changed_file}")
        if not task.acceptance_criteria:
            findings.append("Task is missing acceptance criteria")
        return self.planner.review_builder(
            task=task,
            builder_request_allowed_paths=allowed_prefixes,
            builder_result=builder_result,
            findings=findings,
        )

    def _allowed_paths_for_task(self, task: TaskSpec) -> list[str]:
        prefixes = [
            constraint.split("=", 1)[1]
            for constraint in task.constraints
            if constraint.startswith("allowed_paths=")
        ]
        if not prefixes:
            return ["."]
        return [part.strip() for item in prefixes for part in item.split(",") if part.strip()]

    def _project_run(self, run: RunRecord) -> None:
        self._safe_projection(
            run.run_id,
            lambda: self._project_run_inner(run),
        )

    def _project_run_inner(self, run: RunRecord) -> None:
        database_id = self._require_database("runs")
        existing_page = self.store.get_notion_resource(f"page:run:{run.run_id}")
        page_id = self.notion.upsert_run_page(
            database_id,
            existing_page.notion_id if existing_page is not None else None,
            run,
        )
        self.store.register_notion_resource(
            f"page:run:{run.run_id}",
            "run",
            page_id,
        )

    def _project_approval(self, approval: ApprovalRequest) -> None:
        self._safe_projection(
            approval.run_id,
            lambda: self._project_approval_inner(approval),
        )

    def _project_approval_inner(self, approval: ApprovalRequest) -> None:
        database_id = self._require_database("approvals")
        existing_page = self.store.get_notion_resource(f"page:approval:{approval.approval_id}")
        page_id = self.notion.upsert_approval_page(
            database_id=database_id,
            existing_page_id=existing_page.notion_id if existing_page is not None else None,
            approval_id=approval.approval_id,
            run_id=approval.run_id,
            action_type=approval.action_type,
            payload_digest=approval.payload_digest,
            status=approval.status.value,
            artifact_refs=approval.artifact_refs,
            requested_at=approval.requested_at,
            decided_at=approval.decided_at,
        )
        self.store.register_notion_resource(
            f"page:approval:{approval.approval_id}",
            "approval",
            page_id,
        )

    def _project_memory(self, memory_item: MemoryItem) -> None:
        self._safe_projection(
            memory_item.run_id,
            lambda: self._project_memory_inner(memory_item),
        )

    def _project_memory_inner(self, memory_item: MemoryItem) -> None:
        database_id = self._require_database("memory")
        existing_page = self.store.get_notion_resource(f"page:memory:{memory_item.memory_id}")
        page_id = self.notion.upsert_memory_page(
            database_id,
            existing_page.notion_id if existing_page is not None else None,
            memory_item,
        )
        self.store.register_notion_resource(
            f"page:memory:{memory_item.memory_id}",
            "memory",
            page_id,
        )

    def _project_decision(self, decision: DecisionRecord) -> None:
        self._safe_projection(
            decision.linked_run,
            lambda: self._project_decision_inner(decision),
        )

    def _project_decision_inner(self, decision: DecisionRecord) -> None:
        database_id = self._require_database("decisions")
        existing_page = self.store.get_notion_resource(f"page:decision:{decision.decision_id}")
        page_id = self.notion.upsert_decision_page(
            database_id,
            existing_page.notion_id if existing_page is not None else None,
            decision,
        )
        self.store.register_notion_resource(
            f"page:decision:{decision.decision_id}",
            "decision",
            page_id,
        )

    def _safe_projection(self, run_id: str, callback: Callable[[], None]) -> None:
        try:
            callback()
        except Exception as exc:  # pragma: no cover - defensive integration guard
            logger.warning("Projection failed: %s", exc)
            self.store.append_event(run_id, "projection_failed", {"error": str(exc)})

    def _require_database(self, key: str) -> str:
        entry = self.store.get_notion_resource(f"database:{key}")
        if entry is None:
            raise RuntimeError(f"Notion database not bootstrapped: {key}")
        return entry.notion_id

    @staticmethod
    def _build_approval_blocks(
        task: TaskSpec,
        run: RunRecord,
        approval: ApprovalRequest,
        builder_result: BuilderResult,
    ) -> list[dict[str, object]]:
        changed_files = builder_result.changed_files[:8]
        changed_files_text = "\n".join(f"- `{path}`" for path in changed_files) or "- None"
        if len(builder_result.changed_files) > len(changed_files):
            remaining = len(builder_result.changed_files) - len(changed_files)
            changed_files_text += f"\n- ... and {remaining} more"
        acceptance_text = "\n".join(f"- {item}" for item in task.acceptance_criteria) or "- None"
        description = builder_result.last_message.strip() or run.summary
        return [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "EryzeOS approval requested"},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Task*\n{task.title}"},
                    {"type": "mrkdwn", "text": f"*Approval ID*\n`{approval.approval_id}`"},
                    {"type": "mrkdwn", "text": f"*Run ID*\n`{run.run_id}`"},
                    {"type": "mrkdwn", "text": f"*Policy*\n{task.approval_policy}"},
                ],
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Goal*\n{task.goal}"},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Builder summary*\n{description}"},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Changed files*\n{changed_files_text}"},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Acceptance criteria*\n{acceptance_text}"},
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Approve"},
                        "style": "primary",
                        "action_id": "approve_approval",
                        "value": approval.approval_id,
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Reject"},
                        "style": "danger",
                        "action_id": "reject_approval",
                        "value": approval.approval_id,
                    },
                ],
            },
        ]
