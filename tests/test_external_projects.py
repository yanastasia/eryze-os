from __future__ import annotations

from pathlib import Path

from eryze_os.services.external_projects import (
    ProjectSnapshot,
    _agent_snapshot_rows,
    _chunk_children,
    _render_markdown,
    _table,
    _task_properties,
)


def test_render_markdown_includes_operator_view_sections() -> None:
    snapshot = ProjectSnapshot(
        slug="kidsgo-world",
        display_name="KidsGo World",
        repo_path=Path("/tmp/kidsgo-world"),
        remote_url="https://github.com/example/kidsgo-world.git",
        branch="main",
        status_label="In progress",
        stage_label="Development",
        awaiting_feedback=False,
        priority_label="High",
        priority_rank=1,
        priority_summary="Stabilize the pilot baseline.",
        objective="Keep the pilot reliable.",
        summary="Large refactor in flight.",
        stack=["Vite", "React"],
        repo_state=["Branch: main", "Working tree: dirty"],
        risks=["Docs and runtime may drift."],
        blockers=["No clean checkpoint exists yet."],
        next_actions=["Create a clean checkpoint."],
        task_title="KidsGo World: stabilize pilot baseline",
        task_goal="Produce a clean checkpoint.",
        task_constraints=["repo_path=/tmp/kidsgo-world"],
        task_acceptance=["Checkpoint exists"],
        memory_title="KidsGo World project snapshot",
        memory_content="Status: in progress.",
        decision_title="Keep pilot mode manual-first",
        decision_reason="It lowers operational risk.",
        decision_impact="High",
    )

    markdown = _render_markdown([snapshot], "2026-03-25")

    assert "## KidsGo World" in markdown
    assert "- Priority: `High`" in markdown
    assert "- Stage: `Development`" in markdown
    assert "- Awaiting feedback: `No`" in markdown
    assert "- Operator focus: Stabilize the pilot baseline." in markdown
    assert "### Blockers" in markdown
    assert "- No clean checkpoint exists yet." in markdown


def test_chunk_children_splits_large_dashboard_payloads() -> None:
    children = [
        _table(
            ["A", "B"],
            [[("1", None), ("2", None)] for _ in range(8)],
        )
        for _ in range(3)
    ]

    chunks = _chunk_children(children, max_blocks=20)

    assert len(chunks) == 2
    assert sum(len(chunk) for chunk in chunks) == 3


def test_agent_snapshot_rows_show_latest_signal_and_link() -> None:
    rows = _agent_snapshot_rows(
        planner_rows=[[("2026-03-25 10:00 UTC", None), ("run-1", None), ("Task A", None), ("planning", None), ("Scoped the task", None)]],
        builder_rows=[[("No recent builder activity", None), ("", None), ("", None), ("", None), ("", None)]],
        tester_rows=[[("2026-03-25 10:05 UTC", None), ("run-1", None), ("Task A", None), ("qa", None), ("No blocking findings", None)]],
        memory_rows=[[("2026-03-25 10:10 UTC", None), ("run-1", None), ("Task A", None), ("memory", None), ("Stored decision summary", None)]],
        links={
            "planner_hub": "https://example.com/planner",
            "builder_hub": "https://example.com/builder",
            "tester_auditor_hub": "https://example.com/tester",
            "memory_hub": "https://example.com/memory",
        },
    )

    assert rows[0][0][0] == "Planner"
    assert rows[0][1][0] == "Scoped the task"
    assert rows[1][1][0] == "No recent activity"
    assert rows[3][3][1] == "https://example.com/memory"


def test_task_properties_include_operational_fields_and_relation() -> None:
    snapshot = ProjectSnapshot(
        slug="pautalia",
        display_name="Pautalia",
        repo_path=Path("/tmp/pautalia"),
        remote_url="https://github.com/example/pautalia.git",
        branch="main",
        status_label="In progress",
        stage_label="Testing",
        awaiting_feedback=True,
        priority_label="Medium",
        priority_rank=3,
        priority_summary="Waiting for client feedback before the next release push.",
        objective="Keep the sales site deployable.",
        summary="Client review in progress.",
        stack=["Next.js"],
        repo_state=["Branch: main"],
        risks=["Feedback may alter launch sequencing."],
        blockers=["Awaiting client feedback."],
        next_actions=["Follow up with the client."],
        task_title="Pautalia: validate production runtime and lead flow",
        task_goal="Confirm the release path is stable.",
        task_constraints=["repo_path=/tmp/pautalia"],
        task_acceptance=["Client feedback is reviewed"],
        memory_title="Pautalia project snapshot",
        memory_content="Status: in progress.",
        decision_title="Keep public inventory static",
        decision_reason="It reduces release risk.",
        decision_impact="Medium",
    )

    properties = _task_properties(snapshot, "project-page-id")

    assert properties["Project"] == {"relation": [{"id": "project-page-id"}]}
    assert properties["Project ID"] == {"rich_text": [{"type": "text", "text": {"content": "project-page-id"}}]}
    assert properties["Ready for Run"] == {"checkbox": False}
    assert properties["Stage"] == {"select": {"name": "Testing"}}
    assert properties["Blocked"] == {"checkbox": True}
    assert properties["Awaiting Feedback"] == {"checkbox": True}
    assert properties["Owner"] == {"rich_text": [{"type": "text", "text": {"content": "Anastasia"}}]}
    assert properties["Status"] == {"status": {"name": "In progress"}}
    assert "Next Review" in properties
