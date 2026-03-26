from __future__ import annotations

from pathlib import Path

from eryze_os.runtime.models import ApprovalStatus, RunState, TaskSpec
from eryze_os.runtime.store import RuntimeStore


def test_replay_reconstructs_latest_run_state(tmp_path: Path) -> None:
    store = RuntimeStore(tmp_path / "runtime.db")
    store.initialize()
    task = TaskSpec(
        task_id="task-1",
        project_id="project-1",
        title="Demo task",
        goal="Create the foundation",
        type="Build",
        constraints=[],
        acceptance_criteria=["One"],
        workspace_path=str(tmp_path),
        approval_policy="Patch Apply",
    )

    run = store.create_run(task)
    store.transition_run(
        run.run_id,
        RunState.PLANNING,
        "planner",
        "llama3.2:latest",
        "Planned",
    )
    store.transition_run(
        run.run_id,
        RunState.COMPLETED,
        "memory",
        "mistral:latest",
        "Completed",
    )

    replayed = store.replay_run(run.run_id)

    assert replayed.state == RunState.COMPLETED
    assert replayed.summary == "Completed"
    assert replayed.model == "mistral:latest"


def test_active_run_ignores_terminal_state(tmp_path: Path) -> None:
    store = RuntimeStore(tmp_path / "runtime.db")
    store.initialize()
    task = TaskSpec(
        task_id="task-1",
        project_id="project-1",
        title="Demo task",
        goal="Create the foundation",
        type="Build",
        constraints=[],
        acceptance_criteria=["One"],
        workspace_path=str(tmp_path),
        approval_policy="Patch Apply",
    )

    run = store.create_run(task)
    store.transition_run(
        run.run_id,
        RunState.FAILED,
        "builder",
        "local-codex",
        "Failed",
    )

    assert store.get_active_run_by_task(task.task_id) is None


def test_store_lists_recent_runs_events_and_approvals(tmp_path: Path) -> None:
    store = RuntimeStore(tmp_path / "runtime.db")
    store.initialize()
    task = TaskSpec(
        task_id="task-2",
        project_id="project-2",
        title="Approval task",
        goal="Exercise store listing helpers",
        type="Build",
        constraints=[],
        acceptance_criteria=["One"],
        workspace_path=str(tmp_path),
        approval_policy="Patch Apply",
    )

    run = store.create_run(task)
    store.transition_run(
        run.run_id,
        RunState.AWAITING_APPROVAL,
        "builder",
        "local-codex",
        "Awaiting approval",
    )
    approval = store.create_approval_request(
        run_id=run.run_id,
        action_type="patch_apply",
        payload_digest="digest",
        artifact_refs=["/tmp/patch.diff"],
        target_workspace=str(tmp_path),
        patch_path="/tmp/patch.diff",
    )

    runs = store.list_runs(limit=5)
    events = store.list_recent_events(limit=5)
    approvals = store.list_approval_requests(limit=5)

    assert runs[0].run_id == run.run_id
    assert events[0].event_type == "approval_created"
    assert approvals[0].approval_id == approval.approval_id
    assert approvals[0].status == ApprovalStatus.PENDING
