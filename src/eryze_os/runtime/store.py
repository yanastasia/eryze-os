from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

from eryze_os.runtime.models import (
    ApprovalRequest,
    ApprovalStatus,
    DecisionRecord,
    MemoryItem,
    NotionRegistryEntry,
    RunEvent,
    RunRecord,
    RunState,
    TaskSpec,
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class RuntimeStore:
    REQUIRED_TABLES = frozenset(
        {
            "runs",
            "run_events",
            "approval_requests",
            "memory_items",
            "notion_registry",
        }
    )

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def initialize(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    agent TEXT NOT NULL,
                    model TEXT NOT NULL,
                    state TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    artifact_refs_json TEXT NOT NULL,
                    task_payload_json TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    last_error TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_runs_task_id ON runs(task_id);

                CREATE TABLE IF NOT EXISTS run_events (
                    event_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_run_events_run_id
                ON run_events(run_id, created_at);

                CREATE TABLE IF NOT EXISTS approval_requests (
                    approval_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    payload_digest TEXT NOT NULL,
                    artifact_refs_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    requested_at TEXT NOT NULL,
                    decided_at TEXT,
                    decision_reason TEXT,
                    target_workspace TEXT NOT NULL,
                    patch_path TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS memory_items (
                    memory_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    scope TEXT NOT NULL,
                    content TEXT NOT NULL,
                    review_date TEXT NOT NULL,
                    source_run TEXT NOT NULL,
                    decision_json TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS notion_registry (
                    registry_key TEXT PRIMARY KEY,
                    entity_type TEXT NOT NULL,
                    notion_id TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def is_initialized(self) -> bool:
        if not self.database_path.exists():
            return False
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        table_names = {str(row["name"]) for row in rows}
        return self.REQUIRED_TABLES.issubset(table_names)

    def has_run_for_task(self, task_id: str) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM runs WHERE task_id = ? LIMIT 1",
                (task_id,),
            ).fetchone()
        return row is not None

    def create_run(self, task: TaskSpec) -> RunRecord:
        run = RunRecord(
            run_id=f"run-{uuid.uuid4().hex}",
            task_id=task.task_id,
            project_id=task.project_id,
            agent="planner",
            model="llama3.2",
            state=RunState.QUEUED,
            summary="Run queued",
            task_payload=task,
            started_at=utc_now(),
        )
        event = RunEvent(
            event_id=f"evt-{uuid.uuid4().hex}",
            run_id=run.run_id,
            event_type="run_created",
            payload=run.model_dump_json(),
            created_at=utc_now(),
        )
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO runs (
                    run_id, task_id, project_id, agent, model, state, summary,
                    artifact_refs_json, task_payload_json, started_at, finished_at, last_error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run.run_id,
                    run.task_id,
                    run.project_id,
                    run.agent,
                    run.model,
                    run.state.value,
                    run.summary,
                    json.dumps(run.artifact_refs),
                    run.task_payload.model_dump_json(),
                    run.started_at.isoformat(),
                    None,
                    None,
                ),
            )
            connection.execute(
                """
                INSERT INTO run_events (event_id, run_id, event_type, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.run_id,
                    event.event_type,
                    event.payload,
                    event.created_at.isoformat(),
                ),
            )
        return run

    def append_event(self, run_id: str, event_type: str, payload: dict[str, object]) -> None:
        event = RunEvent(
            event_id=f"evt-{uuid.uuid4().hex}",
            run_id=run_id,
            event_type=event_type,
            payload=json.dumps(payload),
            created_at=utc_now(),
        )
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO run_events (event_id, run_id, event_type, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.run_id,
                    event.event_type,
                    event.payload,
                    event.created_at.isoformat(),
                ),
            )

    def transition_run(
        self,
        run_id: str,
        state: RunState,
        agent: str,
        model: str,
        summary: str,
        artifact_refs: Optional[list[str]] = None,
        last_error: Optional[str] = None,
    ) -> RunRecord:
        current = self.get_run(run_id)
        next_artifacts = artifact_refs if artifact_refs is not None else current.artifact_refs
        finished_at = utc_now() if state in {RunState.COMPLETED, RunState.FAILED} else None
        payload = {
            "state": state.value,
            "agent": agent,
            "model": model,
            "summary": summary,
            "artifact_refs": next_artifacts,
            "finished_at": finished_at.isoformat() if finished_at else None,
            "last_error": last_error,
        }
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO run_events (event_id, run_id, event_type, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    f"evt-{uuid.uuid4().hex}",
                    run_id,
                    "state_transition",
                    json.dumps(payload),
                    utc_now().isoformat(),
                ),
            )
            connection.execute(
                """
                UPDATE runs
                SET agent = ?, model = ?, state = ?, summary = ?, artifact_refs_json = ?,
                    finished_at = COALESCE(?, finished_at), last_error = ?
                WHERE run_id = ?
                """,
                (
                    agent,
                    model,
                    state.value,
                    summary,
                    json.dumps(next_artifacts),
                    finished_at.isoformat() if finished_at else None,
                    last_error,
                    run_id,
                ),
            )
        return self.get_run(run_id)

    def get_run(self, run_id: str) -> RunRecord:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Unknown run_id: {run_id}")
        return self._row_to_run(row)

    def get_run_by_task(self, task_id: str) -> Optional[RunRecord]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM runs WHERE task_id = ? ORDER BY started_at DESC LIMIT 1",
                (task_id,),
            ).fetchone()
        return self._row_to_run(row) if row is not None else None

    def list_runs(self, limit: int = 20) -> list[RunRecord]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT *
                FROM runs
                ORDER BY COALESCE(finished_at, started_at) DESC, started_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [self._row_to_run(row) for row in rows]

    def get_active_run_by_task(self, task_id: str) -> Optional[RunRecord]:
        latest = self.get_run_by_task(task_id)
        if latest is None:
            return None
        if latest.state in {RunState.COMPLETED, RunState.FAILED}:
            return None
        return latest

    def list_run_events(self, run_id: str) -> list[RunEvent]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM run_events WHERE run_id = ? ORDER BY created_at ASC",
                (run_id,),
            ).fetchall()
        events: list[RunEvent] = []
        for row in rows:
            events.append(
                RunEvent(
                    event_id=str(row["event_id"]),
                    run_id=str(row["run_id"]),
                    event_type=str(row["event_type"]),
                    payload=str(row["payload_json"]),
                    created_at=datetime.fromisoformat(str(row["created_at"])),
                )
            )
        return events

    def list_recent_events(self, limit: int = 20) -> list[RunEvent]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM run_events ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            RunEvent(
                event_id=str(row["event_id"]),
                run_id=str(row["run_id"]),
                event_type=str(row["event_type"]),
                payload=str(row["payload_json"]),
                created_at=datetime.fromisoformat(str(row["created_at"])),
            )
            for row in rows
        ]

    def replay_run(self, run_id: str) -> RunRecord:
        events = self.list_run_events(run_id)
        if not events:
            raise KeyError(f"No events found for run_id: {run_id}")
        first_event = events[0]
        if first_event.event_type != "run_created":
            raise ValueError("Replay requires a run_created event as the first event")
        snapshot = RunRecord.model_validate_json(first_event.payload)
        for event in events[1:]:
            if event.event_type != "state_transition":
                continue
            payload = json.loads(event.payload)
            snapshot = snapshot.model_copy(
                update={
                    "agent": str(payload["agent"]),
                    "model": str(payload["model"]),
                    "state": RunState(str(payload["state"])),
                    "summary": str(payload["summary"]),
                    "artifact_refs": [str(item) for item in payload["artifact_refs"]],
                    "finished_at": (
                        datetime.fromisoformat(str(payload["finished_at"]))
                        if payload["finished_at"]
                        else snapshot.finished_at
                    ),
                    "last_error": (
                        str(payload["last_error"])
                        if payload["last_error"] is not None
                        else snapshot.last_error
                    ),
                }
            )
        return snapshot

    def create_approval_request(
        self,
        run_id: str,
        action_type: str,
        payload_digest: str,
        artifact_refs: list[str],
        target_workspace: str,
        patch_path: str,
    ) -> ApprovalRequest:
        approval = ApprovalRequest(
            approval_id=f"apr-{uuid.uuid4().hex}",
            run_id=run_id,
            action_type=action_type,
            payload_digest=payload_digest,
            artifact_refs=artifact_refs,
            status=ApprovalStatus.PENDING,
            requested_at=utc_now(),
            target_workspace=target_workspace,
            patch_path=patch_path,
        )
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO approval_requests (
                    approval_id, run_id, action_type, payload_digest, artifact_refs_json,
                    status, requested_at, decided_at, decision_reason, target_workspace, patch_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    approval.approval_id,
                    approval.run_id,
                    approval.action_type,
                    approval.payload_digest,
                    json.dumps(approval.artifact_refs),
                    approval.status.value,
                    approval.requested_at.isoformat(),
                    None,
                    None,
                    approval.target_workspace,
                    approval.patch_path,
                ),
            )
        self.append_event(
            run_id,
            "approval_created",
            {
                "approval_id": approval.approval_id,
                "payload_digest": approval.payload_digest,
                "patch_path": approval.patch_path,
            },
        )
        return approval

    def get_approval_request(self, approval_id: str) -> ApprovalRequest:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM approval_requests WHERE approval_id = ?",
                (approval_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Unknown approval_id: {approval_id}")
        return ApprovalRequest(
            approval_id=str(row["approval_id"]),
            run_id=str(row["run_id"]),
            action_type=str(row["action_type"]),
            payload_digest=str(row["payload_digest"]),
            artifact_refs=[str(item) for item in json.loads(str(row["artifact_refs_json"]))],
            status=ApprovalStatus(str(row["status"])),
            requested_at=datetime.fromisoformat(str(row["requested_at"])),
            decided_at=(
                datetime.fromisoformat(str(row["decided_at"]))
                if row["decided_at"] is not None
                else None
            ),
            decision_reason=str(row["decision_reason"]) if row["decision_reason"] else None,
            target_workspace=str(row["target_workspace"]),
            patch_path=str(row["patch_path"]),
        )

    def decide_approval(
        self,
        approval_id: str,
        status: ApprovalStatus,
        decision_reason: Optional[str],
    ) -> ApprovalRequest:
        decided_at = utc_now()
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE approval_requests
                SET status = ?, decided_at = ?, decision_reason = ?
                WHERE approval_id = ?
                """,
                (
                    status.value,
                    decided_at.isoformat(),
                    decision_reason,
                    approval_id,
                ),
            )
        approval = self.get_approval_request(approval_id)
        self.append_event(
            approval.run_id,
            "approval_decided",
            {
                "approval_id": approval_id,
                "status": status.value,
                "decision_reason": decision_reason,
            },
        )
        return approval

    def list_approval_requests(self, limit: int = 20) -> list[ApprovalRequest]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT *
                FROM approval_requests
                ORDER BY requested_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [self._row_to_approval(row) for row in rows]

    def add_memory_item(
        self,
        memory_item: MemoryItem,
        decision: Optional[DecisionRecord],
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO memory_items (
                    memory_id, run_id, title, scope, content, review_date, source_run,
                    decision_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    memory_item.memory_id,
                    memory_item.run_id,
                    memory_item.title,
                    memory_item.scope,
                    memory_item.content,
                    memory_item.review_date.isoformat(),
                    memory_item.source_run,
                    decision.model_dump_json() if decision is not None else None,
                    utc_now().isoformat(),
                ),
            )
        self.append_event(
            memory_item.run_id,
            "memory_written",
            {
                "memory_id": memory_item.memory_id,
                "decision_id": decision.decision_id if decision is not None else None,
            },
        )

    def register_notion_resource(
        self,
        registry_key: str,
        entity_type: str,
        notion_id: str,
        metadata: Optional[dict[str, str]] = None,
    ) -> None:
        now = utc_now().isoformat()
        payload = json.dumps(metadata or {})
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO notion_registry (
                    registry_key, entity_type, notion_id, metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(registry_key) DO UPDATE SET
                    notion_id = excluded.notion_id,
                    metadata_json = excluded.metadata_json,
                    updated_at = excluded.updated_at
                """,
                (
                    registry_key,
                    entity_type,
                    notion_id,
                    payload,
                    now,
                    now,
                ),
            )

    def get_notion_resource(self, registry_key: str) -> Optional[NotionRegistryEntry]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM notion_registry WHERE registry_key = ?",
                (registry_key,),
            ).fetchone()
        if row is None:
            return None
        return NotionRegistryEntry(
            registry_key=str(row["registry_key"]),
            entity_type=str(row["entity_type"]),
            notion_id=str(row["notion_id"]),
            metadata={
                str(key): str(value)
                for key, value in json.loads(str(row["metadata_json"])).items()
            },
        )

    def list_memory_items(self) -> list[MemoryItem]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM memory_items ORDER BY created_at ASC",
            ).fetchall()
        items: list[MemoryItem] = []
        for row in rows:
            items.append(
                MemoryItem(
                    memory_id=str(row["memory_id"]),
                    run_id=str(row["run_id"]),
                    title=str(row["title"]),
                    scope=str(row["scope"]),
                    content=str(row["content"]),
                    review_date=datetime.fromisoformat(str(row["review_date"])),
                    source_run=str(row["source_run"]),
                )
            )
        return items

    @staticmethod
    def _row_to_run(row: sqlite3.Row) -> RunRecord:
        return RunRecord(
            run_id=str(row["run_id"]),
            task_id=str(row["task_id"]),
            project_id=str(row["project_id"]),
            agent=str(row["agent"]),
            model=str(row["model"]),
            state=RunState(str(row["state"])),
            summary=str(row["summary"]),
            artifact_refs=[str(item) for item in json.loads(str(row["artifact_refs_json"]))],
            task_payload=TaskSpec.model_validate_json(str(row["task_payload_json"])),
            started_at=datetime.fromisoformat(str(row["started_at"])),
            finished_at=(
                datetime.fromisoformat(str(row["finished_at"]))
                if row["finished_at"] is not None
                else None
            ),
            last_error=str(row["last_error"]) if row["last_error"] else None,
        )

    @staticmethod
    def _row_to_approval(row: sqlite3.Row) -> ApprovalRequest:
        return ApprovalRequest(
            approval_id=str(row["approval_id"]),
            run_id=str(row["run_id"]),
            action_type=str(row["action_type"]),
            payload_digest=str(row["payload_digest"]),
            artifact_refs=[str(item) for item in json.loads(str(row["artifact_refs_json"]))],
            status=ApprovalStatus(str(row["status"])),
            requested_at=datetime.fromisoformat(str(row["requested_at"])),
            decided_at=(
                datetime.fromisoformat(str(row["decided_at"]))
                if row["decided_at"] is not None
                else None
            ),
            decision_reason=str(row["decision_reason"]) if row["decision_reason"] else None,
            target_workspace=str(row["target_workspace"]),
            patch_path=str(row["patch_path"]),
        )
