from __future__ import annotations

import hashlib
import hmac
import time
from pathlib import Path
from urllib.parse import urlencode

import eryze_os.api.app as app_module
from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from eryze_os.api.app import create_app
from eryze_os.config import Settings
from eryze_os.services.external_projects import ExternalProjectSyncResult, HqPageSyncResult
from eryze_os.services.mission_control import (
    MissionApproval,
    MissionControlSnapshot,
    MissionDailySummary,
    MissionEvent,
    MissionExternalProject,
    MissionHealth,
    MissionProject,
    MissionRun,
    MissionStats,
    MissionTask,
)
from eryze_os.services.operator_tools import DailySummaryResult, TaskIntakeResult


def _slack_headers(body: str, signing_secret: str) -> dict[str, str]:
    timestamp = str(int(time.time()))
    base_string = f"v0:{timestamp}:{body}".encode("utf-8")
    signature = "v0=" + hmac.new(
        signing_secret.encode("utf-8"),
        base_string,
        hashlib.sha256,
    ).hexdigest()
    return {
        "content-type": "application/x-www-form-urlencoded",
        "x-slack-request-timestamp": timestamp,
        "x-slack-signature": signature,
    }


def test_health_responds_when_startup_dependencies_are_missing(tmp_path: Path) -> None:
    settings = Settings.model_validate(
        {
            "notion_token": "",
            "notion_parent_page_id": "32e8ff2c0c2b802daa25d05b989b0d74",
            "codex_bin": tmp_path / "missing-codex",
            "runtime_dir": tmp_path / ".eryzeos",
            "demo_workspace_path": tmp_path,
        }
    )
    client = TestClient(create_app(settings=settings))

    response = client.get("/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["runtime_store_ready"] is True
    assert payload["startup_error"] is not None
    assert "NOTION_TOKEN is required" in payload["startup_error"]
    assert "Codex binary not found" in payload["startup_error"]
    assert Path(payload["runtime_database"]).exists()


def test_sync_external_projects_route_returns_structured_result(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    settings = Settings.model_validate(
        {
            "notion_token": "test-token",
            "notion_parent_page_id": "32e8ff2c0c2b802daa25d05b989b0d74",
            "codex_bin": tmp_path / "codex",
            "runtime_dir": tmp_path / ".eryzeos",
            "demo_workspace_path": tmp_path,
        }
    )
    settings.codex_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

    def fake_sync(_: Settings) -> ExternalProjectSyncResult:
        return ExternalProjectSyncResult(
            sync_marker="2026-03-25",
            doc_path=str(tmp_path / "docs" / "external-projects-status.md"),
            synced_projects=["KidsGo World", "Livrea", "Pautalia"],
            project_pages={
                "kidsgo-world": "https://example.com/kidsgo-world",
                "pautalia": "https://example.com/pautalia",
            },
            task_pages={
                "kidsgo-world": "https://example.com/kidsgo-world-task",
                "pautalia": "https://example.com/pautalia-task",
            },
            memory_pages={
                "kidsgo-world": "https://example.com/kidsgo-world-memory",
                "pautalia": "https://example.com/pautalia-memory",
            },
            decision_pages={
                "kidsgo-world": "https://example.com/kidsgo-world-decision",
                "pautalia": "https://example.com/pautalia-decision",
            },
            dashboard_pages={"studio": "https://example.com/studio"},
        )

    monkeypatch.setattr(app_module, "sync_external_projects", fake_sync)
    client = TestClient(create_app(settings=settings))

    response = client.post("/sync/external-projects")

    assert response.status_code == 200
    payload = response.json()["result"]
    assert payload["synced_projects"] == ["KidsGo World", "Livrea", "Pautalia"]
    assert payload["dashboard_pages"]["studio"] == "https://example.com/studio"
    assert payload["project_pages"]["kidsgo-world"] == "https://example.com/kidsgo-world"
    assert payload["project_pages"]["pautalia"] == "https://example.com/pautalia"


def test_sync_hq_eryze_os_route_returns_structured_result(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    settings = Settings.model_validate(
        {
            "notion_token": "test-token",
            "notion_parent_page_id": "32e8ff2c0c2b802daa25d05b989b0d74",
            "eryze_hq_page_id": "2958ff2c0c2b80389059de2c29f48e96",
            "codex_bin": tmp_path / "codex",
            "runtime_dir": tmp_path / ".eryzeos",
            "demo_workspace_path": tmp_path,
        }
    )
    settings.codex_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

    def fake_sync(_: Settings) -> HqPageSyncResult:
        return HqPageSyncResult(
            sync_marker="2026-03-25",
            hq_page_url="https://example.com/hq",
            eryze_os_page_url="https://example.com/hq-os",
            linked_pages={
                "studio_dashboard": "https://example.com/studio",
                "builder_hub": "https://example.com/builder",
            },
        )

    monkeypatch.setattr(app_module, "sync_hq_eryze_os_page", fake_sync)
    client = TestClient(create_app(settings=settings))

    response = client.post("/sync/hq/eryze-os")

    assert response.status_code == 200
    payload = response.json()["result"]
    assert payload["hq_page_url"] == "https://example.com/hq"
    assert payload["eryze_os_page_url"] == "https://example.com/hq-os"
    assert payload["linked_pages"]["studio_dashboard"] == "https://example.com/studio"


def test_daily_summary_route_returns_structured_result(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    settings = Settings.model_validate(
        {
            "notion_token": "test-token",
            "notion_parent_page_id": "32e8ff2c0c2b802daa25d05b989b0d74",
            "codex_bin": tmp_path / "codex",
            "runtime_dir": tmp_path / ".eryzeos",
            "demo_workspace_path": tmp_path,
        }
    )
    settings.codex_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

    def fake_summary(_: Settings, **__: object) -> DailySummaryResult:
        return DailySummaryResult(
            summary_date="2026-03-25",
            timezone_name="Europe/Sofia",
            headline="EryzeOS daily summary for 2026-03-25",
            summary_markdown="# EryzeOS daily summary",
            agent_updates={
                "Planner": ["Planned Task A"],
                "Builder": ["Worked on Task A"],
                "Tester / Auditor": [],
                "Memory": [],
                "Human Approvals": ["Approved Task A"],
            },
            awaiting_feedback_projects=["Pautalia"],
            completed_runs=1,
            failed_runs=0,
            approvals_processed=1,
            posted_to_slack=True,
        )

    monkeypatch.setattr(app_module, "generate_daily_summary", fake_summary)
    client = TestClient(create_app(settings=settings))

    response = client.post("/reports/daily-summary", json={"post_to_slack": True})

    assert response.status_code == 200
    payload = response.json()["result"]
    assert payload["summary_date"] == "2026-03-25"
    assert payload["posted_to_slack"] is True
    assert payload["awaiting_feedback_projects"] == ["Pautalia"]
    assert payload["agent_updates"]["Planner"] == ["Planned Task A"]


def test_task_intake_route_returns_created_task(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    settings = Settings.model_validate(
        {
            "notion_token": "test-token",
            "notion_parent_page_id": "32e8ff2c0c2b802daa25d05b989b0d74",
            "codex_bin": tmp_path / "codex",
            "runtime_dir": tmp_path / ".eryzeos",
            "demo_workspace_path": tmp_path,
        }
    )
    settings.codex_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

    def fake_intake(_: Settings, **__: object) -> TaskIntakeResult:
        return TaskIntakeResult(
            task_id="task-123",
            task_page_url="https://example.com/task-123",
            project_name="Pautalia",
            title="Pautalia: address customer feedback",
            kind="customer_feedback",
            stage="Testing",
            status="Not started",
            ready_for_run=False,
            workspace_path="/tmp/pautalia",
        )

    monkeypatch.setattr(app_module, "create_task_intake", fake_intake)
    client = TestClient(create_app(settings=settings))

    response = client.post(
        "/tasks/intake",
        json={
            "project": "Pautalia",
            "kind": "customer_feedback",
            "notes": "Customer says the lead form validation needs fixing.",
        },
    )

    assert response.status_code == 200
    payload = response.json()["result"]
    assert payload["project_name"] == "Pautalia"
    assert payload["kind"] == "customer_feedback"
    assert payload["stage"] == "Testing"
    assert payload["task_page_url"] == "https://example.com/task-123"


def test_slack_commands_help_returns_usage(tmp_path: Path) -> None:
    settings = Settings.model_validate(
        {
            "notion_token": "test-token",
            "notion_parent_page_id": "32e8ff2c0c2b802daa25d05b989b0d74",
            "slack_signing_secret": "test-secret",
            "codex_bin": tmp_path / "codex",
            "runtime_dir": tmp_path / ".eryzeos",
            "demo_workspace_path": tmp_path,
        }
    )
    settings.codex_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    client = TestClient(create_app(settings=settings))

    body = urlencode({"command": "/eryzeos", "text": "help"})
    response = client.post("/slack/commands", content=body, headers=_slack_headers(body, "test-secret"))

    assert response.status_code == 200
    payload = response.json()
    assert payload["response_type"] == "ephemeral"
    assert "EryzeOS Slack commands" in payload["text"] or payload["blocks"][0]["text"]["text"] == "EryzeOS Slack commands"


def test_slack_commands_queue_background_work(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    settings = Settings.model_validate(
        {
            "notion_token": "test-token",
            "notion_parent_page_id": "32e8ff2c0c2b802daa25d05b989b0d74",
            "slack_signing_secret": "test-secret",
            "codex_bin": tmp_path / "codex",
            "runtime_dir": tmp_path / ".eryzeos",
            "demo_workspace_path": tmp_path,
        }
    )
    settings.codex_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    captured: dict[str, str] = {}

    def fake_complete_slack_command(**kwargs: object) -> None:
        captured["text"] = str(kwargs["text"])
        captured["requested_by"] = str(kwargs["requested_by"])

    monkeypatch.setattr(app_module, "_complete_slack_command", fake_complete_slack_command)
    client = TestClient(create_app(settings=settings))

    body = urlencode(
        {
            "command": "/eryzeos",
            "text": "feedback Pautalia | Customer says the lead form validation is broken.",
            "response_url": "https://example.com/response",
            "user_name": "anastasia",
        }
    )
    response = client.post("/slack/commands", content=body, headers=_slack_headers(body, "test-secret"))

    assert response.status_code == 200
    assert response.json()["text"] == "EryzeOS is processing your command..."
    assert captured["requested_by"] == "anastasia"
    assert captured["text"].startswith("feedback Pautalia")


def test_mission_control_page_serves_html(tmp_path: Path) -> None:
    settings = Settings.model_validate(
        {
            "notion_token": "test-token",
            "notion_parent_page_id": "32e8ff2c0c2b802daa25d05b989b0d74",
            "codex_bin": tmp_path / "codex",
            "runtime_dir": tmp_path / ".eryzeos",
            "demo_workspace_path": tmp_path,
        }
    )
    settings.codex_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    client = TestClient(create_app(settings=settings))

    response = client.get("/mission-control")

    assert response.status_code == 200
    assert "EryzeOS Mission Control" in response.text


def test_mission_control_snapshot_route_returns_structured_result(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    settings = Settings.model_validate(
        {
            "notion_token": "test-token",
            "notion_parent_page_id": "32e8ff2c0c2b802daa25d05b989b0d74",
            "codex_bin": tmp_path / "codex",
            "runtime_dir": tmp_path / ".eryzeos",
            "demo_workspace_path": tmp_path,
        }
    )
    settings.codex_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

    def fake_snapshot(_: Settings) -> MissionControlSnapshot:
        return MissionControlSnapshot(
            generated_at="2026-03-26T10:00:00+00:00",
            health=MissionHealth(
                app_name="EryzeOS",
                startup_error=None,
                runtime_database="/tmp/runtime.db",
                runtime_store_ready=True,
                notion_connected=True,
                notion_error=None,
            ),
            stats=MissionStats(
                active_runs=2,
                pending_approvals=1,
                ready_tasks=3,
                blocked_tasks=1,
                awaiting_feedback_projects=1,
            ),
            projects=[
                MissionProject(
                    page_id="project-1",
                    page_url="https://example.com/project-1",
                    name="Pautalia",
                    status="In progress",
                    stage="Testing",
                    awaiting_feedback=True,
                    objective="Ship the next client-ready revision.",
                )
            ],
            tasks=[
                MissionTask(
                    page_id="task-1",
                    page_url="https://example.com/task-1",
                    title="Fix client notes",
                    project_name="Pautalia",
                    status="In progress",
                    stage="Testing",
                    ready_for_run=True,
                    blocked=False,
                    awaiting_feedback=False,
                    owner="Anastasia",
                    next_review="2026-03-27",
                )
            ],
            runs=[
                MissionRun(
                    run_id="run-1",
                    task_title="Fix client notes",
                    state="awaiting_approval",
                    agent="builder",
                    model="local-codex",
                    started_at="2026-03-26T09:00:00+00:00",
                    finished_at=None,
                    summary="Awaiting approval",
                )
            ],
            approvals=[
                MissionApproval(
                    approval_id="apr-1",
                    run_id="run-1",
                    status="pending",
                    action_type="patch_apply",
                    requested_at="2026-03-26T09:30:00+00:00",
                    decided_at=None,
                    target_workspace="/tmp/workspace",
                )
            ],
            recent_events=[
                MissionEvent(
                    created_at="2026-03-26T09:30:00+00:00",
                    run_id="run-1",
                    task_title="Fix client notes",
                    agent="builder",
                    event_type="state_transition",
                    summary="Awaiting approval",
                )
            ],
            external_projects=[
                MissionExternalProject(
                    name="Pautalia",
                    slug="pautalia",
                    priority="Medium",
                    stage="Testing",
                    awaiting_feedback=True,
                    summary="Waiting on client review.",
                    blocker="Client feedback",
                    next_action="Follow up tomorrow.",
                )
            ],
            daily_summary=MissionDailySummary(
                summary_date="2026-03-25",
                headline="Daily summary",
                summary_markdown="# Daily summary",
                agent_updates={"Planner": ["Scoped work"]},
                awaiting_feedback_projects=["Pautalia"],
            ),
            links={"projects_database": "https://example.com/projects"},
        )

    monkeypatch.setattr(app_module, "build_mission_control_snapshot", fake_snapshot)
    client = TestClient(create_app(settings=settings))

    response = client.get("/api/mission-control/snapshot")

    assert response.status_code == 200
    payload = response.json()["result"]
    assert payload["stats"]["pending_approvals"] == 1
    assert payload["projects"][0]["name"] == "Pautalia"
    assert payload["tasks"][0]["ready_for_run"] is True
    assert payload["approvals"][0]["approval_id"] == "apr-1"
