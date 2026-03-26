from __future__ import annotations

from datetime import datetime
from typing import Optional, cast

import httpx

from eryze_os.runtime.models import BootstrapResult, DecisionRecord, MemoryItem, RunRecord, TaskSpec


class NotionClient:
    DATABASE_KEYS = ("projects", "tasks", "runs", "approvals", "memory", "decisions")
    LATEST_DATA_SOURCE_VERSION = "2026-03-11"
    PROJECT_STAGE_OPTIONS = [
        {"name": "Proposal", "color": "gray"},
        {"name": "Design", "color": "blue"},
        {"name": "Development", "color": "yellow"},
        {"name": "Testing", "color": "orange"},
        {"name": "Launch", "color": "green"},
    ]

    def __init__(self, token: str, notion_version: str, parent_page_id: str) -> None:
        self.parent_page_id = parent_page_id
        self._client = httpx.Client(
            base_url="https://api.notion.com/v1",
            headers={
                "Authorization": f"Bearer {token}",
                "Notion-Version": notion_version,
                "Content-Type": "application/json",
            },
            timeout=60.0,
        )

    def close(self) -> None:
        self._client.close()

    def bootstrap_workspace(
        self,
        existing_database_ids: dict[str, str],
        demo_project_name: str,
        demo_workspace_path: str,
        existing_project_page_id: Optional[str],
        existing_task_page_id: Optional[str],
    ) -> BootstrapResult:
        database_ids = dict(existing_database_ids)
        for key, title, properties in self._database_definitions():
            if key in database_ids:
                continue
            discovered_id = self._find_database_id(title)
            if discovered_id is not None:
                database_ids[key] = discovered_id
                continue
            response = self._client.post(
                "/databases",
                json={
                    "parent": {"type": "page_id", "page_id": self.parent_page_id},
                    "title": [self._text(title)],
                    "properties": properties,
                },
            )
            response.raise_for_status()
            database_ids[key] = str(response.json()["id"])
        self.ensure_projects_schema(database_ids["projects"])
        self.ensure_tasks_schema(database_ids["tasks"], database_ids["projects"])
        project_page_id = existing_project_page_id or self.create_page(
            database_ids["projects"],
            {
                "Name": {"title": [self._text(demo_project_name)]},
                "Status": {"status": {"name": "In progress"}},
                "Stage": {"select": {"name": "Development"}},
                "Awaiting Feedback": {"checkbox": False},
                "Objective": {
                    "rich_text": [self._text("Bootstrap the first local EryzeOS loop")]
                },
            },
        )
        task_page_id = existing_task_page_id or self.create_page(
            database_ids["tasks"],
            {
                "Title": {"title": [self._text("Implement EryzeOS foundation")]},
                "Project ID": {"rich_text": [self._text(project_page_id)]},
                "Project": {"relation": [{"id": project_page_id}]},
                "Status": {"status": {"name": "Not started"}},
                "Ready for Run": {"checkbox": True},
                "Stage": {"select": {"name": "Development"}},
                "Blocked": {"checkbox": False},
                "Awaiting Feedback": {"checkbox": False},
                "Owner": {"rich_text": [self._text("Anastasia")]},
                "Next Review": {
                    "date": {"start": datetime.utcnow().date().isoformat()}
                },
                "Goal": {
                    "rich_text": [self._text("Bootstrap the local V1 orchestration loop")]
                },
                "Type": {"select": {"name": "Build"}},
                "Constraints": {"rich_text": [self._text("Target Python 3.11+")]},
                "Acceptance Criteria": {
                    "rich_text": [
                        self._text("Health endpoint responds"),
                        self._text("Runtime store initializes"),
                    ]
                },
                "Workspace Path": {"rich_text": [self._text(demo_workspace_path)]},
                "Approval Policy": {"select": {"name": "Patch Apply"}},
            },
        )
        return BootstrapResult(
            database_ids=database_ids,
            seeded_project_page_id=project_page_id,
            seeded_task_page_id=task_page_id,
        )

    def create_page(self, database_id: str, properties: dict[str, object]) -> str:
        response = self._client.post(
            "/pages",
            json={
                "parent": {"database_id": database_id},
                "properties": properties,
            },
        )
        response.raise_for_status()
        return str(response.json()["id"])

    def update_page(self, page_id: str, properties: dict[str, object]) -> None:
        response = self._client.patch(
            f"/pages/{page_id}",
            json={"properties": properties},
        )
        response.raise_for_status()

    def append_children(self, block_id: str, children: list[dict[str, object]]) -> None:
        for index in range(0, len(children), 50):
            response = self._client.patch(
                f"/blocks/{block_id}/children",
                json={"children": children[index : index + 50]},
            )
            response.raise_for_status()

    def ensure_projects_schema(self, database_id: str) -> None:
        data_source_id = self.primary_data_source_id(database_id)
        update_response = self._client.patch(
            f"/data_sources/{data_source_id}",
            headers={"Notion-Version": self.LATEST_DATA_SOURCE_VERSION},
            json={
                "properties": {
                    "Stage": {"select": {"options": self.PROJECT_STAGE_OPTIONS}},
                    "Awaiting Feedback": {"checkbox": {}},
                }
            },
        )
        update_response.raise_for_status()

    def ensure_tasks_schema(self, tasks_database_id: str, projects_database_id: str) -> None:
        tasks_data_source_id = self.primary_data_source_id(tasks_database_id)
        projects_data_source_id = self.primary_data_source_id(projects_database_id)
        update_response = self._client.patch(
            f"/data_sources/{tasks_data_source_id}",
            headers={"Notion-Version": self.LATEST_DATA_SOURCE_VERSION},
            json={
                "properties": {
                    "Ready for Run": {"checkbox": {}},
                    "Stage": {"select": {"options": self.PROJECT_STAGE_OPTIONS}},
                    "Blocked": {"checkbox": {}},
                    "Awaiting Feedback": {"checkbox": {}},
                    "Owner": {"rich_text": {}},
                    "Next Review": {"date": {}},
                    "Project": {
                        "relation": {
                            "data_source_id": projects_data_source_id,
                            "dual_property": {
                                "synced_property_name": "Tasks",
                            },
                        }
                    },
                }
            },
        )
        update_response.raise_for_status()

    def primary_data_source_id(self, database_id: str) -> str:
        response = self._client.get(
            f"/databases/{database_id}",
            headers={"Notion-Version": self.LATEST_DATA_SOURCE_VERSION},
        )
        response.raise_for_status()
        data_sources = response.json().get("data_sources", [])
        if not data_sources:
            raise ValueError(f"Database {database_id} has no data sources")
        return str(data_sources[0]["id"])

    def query_ready_task(self, tasks_database_id: str) -> Optional[TaskSpec]:
        response = self._client.post(
            f"/databases/{tasks_database_id}/query",
            json={
                "page_size": 1,
                "filter": {
                    "and": [
                        {
                            "property": "Status",
                            "status": {"equals": "Not started"},
                        },
                        {
                            "property": "Ready for Run",
                            "checkbox": {"equals": True},
                        },
                    ]
                },
                "sorts": [{"timestamp": "created_time", "direction": "ascending"}],
            },
        )
        response.raise_for_status()
        payload = response.json()
        results = payload.get("results", [])
        if not results:
            return None
        page = results[0]
        properties = page["properties"]
        return TaskSpec(
            task_id=str(page["id"]),
            project_id=(
                self._rich_text_value(properties, "Project ID")
                or self._relation_first_id(properties, "Project")
                or "project-unknown"
            ),
            title=self._title_value(properties, "Title"),
            goal=self._rich_text_value(properties, "Goal"),
            type=self._select_value(properties, "Type") or "Build",
            constraints=self._rich_text_lines(properties, "Constraints"),
            acceptance_criteria=self._rich_text_lines(properties, "Acceptance Criteria"),
            workspace_path=self._rich_text_value(properties, "Workspace Path"),
            approval_policy=self._select_value(properties, "Approval Policy") or "Patch Apply",
        )

    def query_database_pages(
        self,
        database_id: str,
        *,
        page_size: int = 100,
        filter_payload: Optional[dict[str, object]] = None,
        sorts: Optional[list[dict[str, object]]] = None,
    ) -> list[dict[str, object]]:
        pages: list[dict[str, object]] = []
        next_cursor: Optional[str] = None
        while True:
            payload: dict[str, object] = {"page_size": page_size}
            if filter_payload is not None:
                payload["filter"] = filter_payload
            if sorts is not None:
                payload["sorts"] = sorts
            if next_cursor is not None:
                payload["start_cursor"] = next_cursor
            response = self._client.post(f"/databases/{database_id}/query", json=payload)
            response.raise_for_status()
            result = response.json()
            pages.extend(
                item
                for item in result.get("results", [])
                if isinstance(item, dict)
            )
            if not result.get("has_more"):
                break
            cursor = result.get("next_cursor")
            next_cursor = str(cursor) if cursor is not None else None
            if next_cursor is None:
                break
        return pages

    def update_task_status(self, task_page_id: str, status: str) -> None:
        self.update_page(
            task_page_id,
            {
                "Status": {"status": {"name": self._task_status_name(status)}},
            },
        )

    def update_project_last_run(self, project_page_id: str, run_id: str) -> None:
        self.update_page(
            project_page_id,
            {
                "Last Run": {"rich_text": [self._text(run_id)]},
            },
        )

    def upsert_run_page(
        self,
        database_id: str,
        existing_page_id: Optional[str],
        run: RunRecord,
    ) -> str:
        properties = {
            "Run ID": {"title": [self._text(run.run_id)]},
            "Task ID": {"rich_text": [self._text(run.task_id)]},
            "State": {"status": {"name": self._generic_status_name(run.state.value)}},
            "Agent": {"select": {"name": run.agent}},
            "Model": {"rich_text": [self._text(run.model)]},
            "Summary": {"rich_text": [self._text(run.summary)]},
            "Artifacts": {"rich_text": [self._text("\n".join(run.artifact_refs))]},
            "Started At": {"date": {"start": run.started_at.isoformat()}},
            "Finished At": {
                "date": {"start": run.finished_at.isoformat()}
                if run.finished_at is not None
                else None
            },
        }
        return self._upsert_page(database_id, existing_page_id, properties)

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
        properties = {
            "Approval ID": {"title": [self._text(approval_id)]},
            "Run ID": {"rich_text": [self._text(run_id)]},
            "Action Type": {"select": {"name": action_type}},
            "Payload Digest": {"rich_text": [self._text(payload_digest)]},
            "Status": {"status": {"name": self._approval_status_name(status)}},
            "Artifacts": {"rich_text": [self._text("\n".join(artifact_refs))]},
            "Requested At": {"date": {"start": requested_at.isoformat()}},
            "Decided At": {
                "date": {"start": decided_at.isoformat()}
                if decided_at is not None
                else None
            },
        }
        return self._upsert_page(database_id, existing_page_id, properties)

    def upsert_memory_page(
        self,
        database_id: str,
        existing_page_id: Optional[str],
        memory_item: MemoryItem,
    ) -> str:
        properties = {
            "Title": {"title": [self._text(memory_item.title)]},
            "Scope": {"select": {"name": memory_item.scope}},
            "Content": {"rich_text": [self._text(memory_item.content)]},
            "Source Run": {"rich_text": [self._text(memory_item.source_run)]},
            "Review Date": {"date": {"start": memory_item.review_date.isoformat()}},
        }
        return self._upsert_page(database_id, existing_page_id, properties)

    def upsert_decision_page(
        self,
        database_id: str,
        existing_page_id: Optional[str],
        decision: DecisionRecord,
    ) -> str:
        properties = {
            "Decision": {"title": [self._text(decision.title)]},
            "Reason": {"rich_text": [self._text(decision.reason)]},
            "Impact": {"select": {"name": decision.impact.title()}},
            "Reversible": {"checkbox": decision.reversible},
            "Linked Run": {"rich_text": [self._text(decision.linked_run)]},
        }
        return self._upsert_page(database_id, existing_page_id, properties)

    def _upsert_page(
        self,
        database_id: str,
        existing_page_id: Optional[str],
        properties: dict[str, object],
    ) -> str:
        if existing_page_id:
            self.update_page(existing_page_id, properties)
            return existing_page_id
        return self.create_page(database_id, properties)

    def _database_definitions(self) -> list[tuple[str, str, dict[str, object]]]:
        return [
            (
                "projects",
                "Projects",
                {
                    "Name": {"title": {}},
                    "Status": {"status": {}},
                    "Stage": {"select": {"options": self.PROJECT_STAGE_OPTIONS}},
                    "Awaiting Feedback": {"checkbox": {}},
                    "Objective": {"rich_text": {}},
                    "Last Run": {"rich_text": {}},
                },
            ),
            (
                "tasks",
                "Tasks",
                {
                    "Title": {"title": {}},
                    "Project ID": {"rich_text": {}},
                    "Status": {"status": {}},
                    "Ready for Run": {"checkbox": {}},
                    "Stage": {"select": {"options": self.PROJECT_STAGE_OPTIONS}},
                    "Blocked": {"checkbox": {}},
                    "Awaiting Feedback": {"checkbox": {}},
                    "Owner": {"rich_text": {}},
                    "Next Review": {"date": {}},
                    "Goal": {"rich_text": {}},
                    "Type": {"select": {"options": [{"name": "Build"}, {"name": "Ops"}]}},
                    "Constraints": {"rich_text": {}},
                    "Acceptance Criteria": {"rich_text": {}},
                    "Workspace Path": {"rich_text": {}},
                    "Approval Policy": {
                        "select": {"options": [{"name": "Patch Apply"}, {"name": "Manual"}]}
                    },
                },
            ),
            (
                "runs",
                "Runs",
                {
                    "Run ID": {"title": {}},
                    "Task ID": {"rich_text": {}},
                    "State": {"status": {}},
                    "Agent": {"select": {"options": [{"name": "planner"}, {"name": "builder"}, {"name": "qa"}, {"name": "memory"}]}},
                    "Model": {"rich_text": {}},
                    "Summary": {"rich_text": {}},
                    "Artifacts": {"rich_text": {}},
                    "Started At": {"date": {}},
                    "Finished At": {"date": {}},
                },
            ),
            (
                "approvals",
                "Approvals",
                {
                    "Approval ID": {"title": {}},
                    "Run ID": {"rich_text": {}},
                    "Action Type": {"select": {"options": [{"name": "patch_apply"}]}},
                    "Payload Digest": {"rich_text": {}},
                    "Status": {"status": {}},
                    "Artifacts": {"rich_text": {}},
                    "Requested At": {"date": {}},
                    "Decided At": {"date": {}},
                },
            ),
            (
                "memory",
                "Memory",
                {
                    "Title": {"title": {}},
                    "Scope": {"select": {"options": [{"name": "Project"}, {"name": "Studio"}]}},
                    "Content": {"rich_text": {}},
                    "Source Run": {"rich_text": {}},
                    "Review Date": {"date": {}},
                },
            ),
            (
                "decisions",
                "Decisions",
                {
                    "Decision": {"title": {}},
                    "Reason": {"rich_text": {}},
                    "Impact": {"select": {"options": [{"name": "Low"}, {"name": "Medium"}, {"name": "High"}]}},
                    "Reversible": {"checkbox": {}},
                    "Linked Run": {"rich_text": {}},
                },
            ),
        ]

    def _find_database_id(self, title: str) -> Optional[str]:
        response = self._client.post(
            "/search",
            json={
                "query": title,
                "filter": {"value": "database", "property": "object"},
            },
        )
        response.raise_for_status()
        payload = response.json()
        for result in payload.get("results", []):
            parent = result.get("parent", {})
            if parent.get("type") != "page_id":
                continue
            if str(parent.get("page_id", "")).replace("-", "") != self.parent_page_id:
                continue
            if self._plain_title(result.get("title", [])) != title:
                continue
            return str(result["id"])
        return None

    @staticmethod
    def _text(content: str) -> dict[str, object]:
        return {"type": "text", "text": {"content": content[:1900]}}

    @staticmethod
    def _plain_title(items: list[dict[str, object]]) -> str:
        return "".join(str(item.get("plain_text", "")) for item in items)

    @staticmethod
    def _title_value(properties: dict[str, object], key: str) -> str:
        property_value = cast(dict[str, object], properties[key])
        title_items = cast(list[dict[str, object]], property_value["title"])
        if not title_items:
            return ""
        return str(title_items[0]["plain_text"])

    @staticmethod
    def _rich_text_value(properties: dict[str, object], key: str) -> str:
        property_value = cast(dict[str, object], properties[key])
        rich_text_items = cast(list[dict[str, object]], property_value["rich_text"])
        return "\n".join(str(item["plain_text"]) for item in rich_text_items)

    @classmethod
    def _rich_text_lines(cls, properties: dict[str, object], key: str) -> list[str]:
        value = cls._rich_text_value(properties, key)
        return [line.strip() for line in value.splitlines() if line.strip()]

    @staticmethod
    def _select_value(properties: dict[str, object], key: str) -> Optional[str]:
        property_value = cast(dict[str, object], properties[key])
        selected = property_value.get("select")
        if not selected:
            return None
        return str(cast(dict[str, object], selected)["name"])

    @staticmethod
    def _status_value(properties: dict[str, object], key: str) -> Optional[str]:
        property_value = cast(dict[str, object], properties.get(key, {}))
        selected = property_value.get("status")
        if not isinstance(selected, dict):
            return None
        name = selected.get("name")
        return str(name) if name is not None else None

    @staticmethod
    def _checkbox_value(properties: dict[str, object], key: str) -> bool:
        property_value = cast(dict[str, object], properties.get(key, {}))
        checked = property_value.get("checkbox")
        return bool(checked)

    @staticmethod
    def _date_start_value(properties: dict[str, object], key: str) -> Optional[str]:
        property_value = cast(dict[str, object], properties.get(key, {}))
        date_payload = property_value.get("date")
        if not isinstance(date_payload, dict):
            return None
        start = date_payload.get("start")
        return str(start) if start is not None else None

    @staticmethod
    def _relation_first_id(properties: dict[str, object], key: str) -> Optional[str]:
        property_value = cast(dict[str, object], properties.get(key, {}))
        relation_items = property_value.get("relation")
        if not isinstance(relation_items, list) or not relation_items:
            return None
        first_item = relation_items[0]
        if not isinstance(first_item, dict):
            return None
        related_id = first_item.get("id")
        return str(related_id) if related_id is not None else None

    @staticmethod
    def _relation_ids(properties: dict[str, object], key: str) -> list[str]:
        property_value = cast(dict[str, object], properties.get(key, {}))
        relation_items = property_value.get("relation")
        if not isinstance(relation_items, list):
            return []
        ids: list[str] = []
        for item in relation_items:
            if not isinstance(item, dict):
                continue
            related_id = item.get("id")
            if related_id is not None:
                ids.append(str(related_id))
        return ids

    @staticmethod
    def _run_state_label(state: str) -> str:
        return state.replace("_", " ").title()

    @staticmethod
    def _generic_status_name(state: str) -> str:
        if state in {"completed", "approved", "rejected"}:
            return "Done"
        if state in {"queued", "pending", "not_started"}:
            return "Not started"
        return "In progress"

    @staticmethod
    def _task_status_name(status: str) -> str:
        mapping = {
            "Ready": "Not started",
            "Backlog": "Not started",
            "Not started": "Not started",
            "Doing": "In progress",
            "In progress": "In progress",
            "Review": "In progress",
            "Blocked": "In progress",
            "Done": "Done",
        }
        return mapping.get(status, "In progress")

    @staticmethod
    def _approval_status_name(status: str) -> str:
        mapping = {
            "pending": "In progress",
            "approved": "Done",
            "rejected": "Done",
        }
        return mapping.get(status, "In progress")
