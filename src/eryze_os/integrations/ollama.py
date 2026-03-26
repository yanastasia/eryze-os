from __future__ import annotations

import json
import re
import uuid
from datetime import timedelta
from typing import Any

import httpx

from pydantic import ValidationError

from eryze_os.runtime.models import (
    BuilderResult,
    DecisionRecord,
    MemoryItem,
    MemorySummary,
    PlanResult,
    QAResult,
    RunRecord,
    TaskSpec,
)
from eryze_os.runtime.store import utc_now


class OllamaClient:
    def __init__(self, base_url: str) -> None:
        self._client = httpx.Client(base_url=base_url, timeout=60.0)

    def close(self) -> None:
        self._client.close()

    def generate(self, prompt: str, model: str) -> str:
        response = self._client.post(
            "/api/generate",
            json={
                "model": model,
                "prompt": prompt,
                "stream": False,
            },
        )
        response.raise_for_status()
        payload = response.json()
        return str(payload["response"])

    def plan_task(self, task: TaskSpec) -> PlanResult:
        prompt = (
            "Return compact JSON with keys summary, execution_prompt, checklist.\n"
            f"Task title: {task.title}\n"
            f"Goal: {task.goal}\n"
            f"Constraints: {task.constraints}\n"
            f"Acceptance: {task.acceptance_criteria}\n"
        )
        raw = self.generate(prompt, "llama3.2:latest")
        candidate = self._extract_json_object(raw)
        try:
            data = json.loads(candidate)
            normalized = self._normalize_plan_payload(data, task)
            parsed = PlanResult.model_validate(normalized)
            execution_prompt = self._normalize_execution_prompt(parsed.execution_prompt, task)
            checklist = parsed.checklist or task.acceptance_criteria
            return parsed.model_copy(
                update={
                    "summary": parsed.summary.strip() or task.goal,
                    "execution_prompt": execution_prompt,
                    "checklist": checklist,
                }
            )
        except (json.JSONDecodeError, ValidationError, TypeError, ValueError):
            return PlanResult(
                summary=task.goal,
                execution_prompt=task.goal,
                checklist=task.acceptance_criteria,
            )

    def review_builder(
        self,
        task: TaskSpec,
        builder_request_allowed_paths: list[str],
        builder_result: BuilderResult,
        findings: list[str],
    ) -> QAResult:
        prompt = (
            "Review the builder result. Return JSON with keys passed, summary, findings.\n"
            f"Task goal: {task.goal}\n"
            f"Acceptance criteria: {task.acceptance_criteria}\n"
            f"Allowed paths: {builder_request_allowed_paths}\n"
            f"Changed files: {builder_result.changed_files}\n"
            f"Builder summary: {builder_result.last_message}\n"
            f"Deterministic findings: {findings}\n"
        )
        raw = self.generate(prompt, "llama3.2:latest")
        try:
            data = json.loads(raw)
            parsed = QAResult.model_validate(data)
        except json.JSONDecodeError:
            parsed = QAResult(
                passed=len(findings) == 0,
                summary=raw,
                findings=findings,
            )
        if findings and parsed.passed:
            return QAResult(
                passed=False,
                summary=parsed.summary,
                findings=list(dict.fromkeys(parsed.findings + findings)),
            )
        return parsed

    def summarize_run(self, run: RunRecord) -> MemorySummary:
        prompt = (
            "Return compact JSON with keys memory_item and decision.\n"
            "memory_item must include title, scope, content. decision may be null.\n"
            f"Run summary: {run.summary}\n"
            f"Task title: {run.task_payload.title}\n"
            f"Artifacts: {run.artifact_refs}\n"
        )
        raw = self.generate(prompt, "mistral:latest")
        try:
            data = json.loads(raw)
            memory_payload = dict(data["memory_item"])
            decision_data = data.get("decision")
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            memory_payload = {
                "title": run.task_payload.title,
                "scope": "Project",
                "content": run.summary,
            }
            decision_data = None
        memory_item = MemoryItem(
            memory_id=f"mem-{uuid.uuid4().hex}",
            run_id=run.run_id,
            title=str(memory_payload["title"]),
            scope=str(memory_payload["scope"]),
            content=str(memory_payload["content"]),
            review_date=utc_now() + timedelta(days=30),
            source_run=run.run_id,
        )
        decision = None
        if isinstance(decision_data, dict):
            decision = DecisionRecord(
                decision_id=f"dec-{uuid.uuid4().hex}",
                title=str(decision_data.get("title", f"Decision from {run.run_id}")),
                reason=str(decision_data.get("reason", run.summary)),
                impact=str(decision_data.get("impact", "medium")),
                reversible=bool(decision_data.get("reversible", True)),
                linked_run=run.run_id,
            )
        return MemorySummary(memory_item=memory_item, decision=decision)

    @staticmethod
    def _extract_json_object(raw: str) -> str:
        fence_match = re.search(r"```json\s*(\{.*\})\s*```", raw, flags=re.DOTALL)
        if fence_match is not None:
            return fence_match.group(1)
        brace_match = re.search(r"(\{.*\})", raw, flags=re.DOTALL)
        if brace_match is not None:
            return brace_match.group(1)
        return raw

    @staticmethod
    def _normalize_plan_payload(data: Any, task: TaskSpec) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise TypeError("Planner payload must be a JSON object")
        raw_checklist = data.get("checklist", task.acceptance_criteria)
        normalized_checklist: list[str] = []
        if isinstance(raw_checklist, list):
            for item in raw_checklist:
                if isinstance(item, str):
                    normalized_checklist.append(item)
                elif isinstance(item, dict):
                    description = item.get("description") or item.get("title") or item.get("value")
                    if description:
                        normalized_checklist.append(str(description))
        return {
            "summary": str(data.get("summary", task.goal)),
            "execution_prompt": str(data.get("execution_prompt", task.goal)),
            "checklist": normalized_checklist or task.acceptance_criteria,
        }

    @staticmethod
    def _normalize_execution_prompt(raw_prompt: str, task: TaskSpec) -> str:
        prompt = raw_prompt.strip()
        if not prompt:
            return task.goal
        if len(prompt) < 20:
            return task.goal
        normalized_constraints = {item.strip().lower() for item in task.constraints}
        normalized_acceptance = {item.strip().lower() for item in task.acceptance_criteria}
        if prompt.lower() in normalized_constraints or prompt.lower() in normalized_acceptance:
            return task.goal
        return prompt
