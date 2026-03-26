from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


_NOTION_ID_PATTERN = re.compile(r"([0-9a-fA-F]{32})")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    app_name: str = "EryzeOS"
    app_env: str = Field(default="development", validation_alias="ERYZE_APP_ENV")
    notion_token: str = Field(default="", validation_alias="NOTION_TOKEN")
    notion_parent_page_id: str = Field(
        default="32e8ff2c0c2b802daa25d05b989b0d74",
        validation_alias="NOTION_PARENT_PAGE_ID",
    )
    eryze_hq_page_id: str = Field(
        default="2958ff2c0c2b80389059de2c29f48e96",
        validation_alias="ERYZE_HQ_PAGE_ID",
    )
    eryze_hq_os_page_title: str = Field(
        default="Eryze OS",
        validation_alias="ERYZE_HQ_OS_PAGE_TITLE",
    )
    notion_version: str = Field(
        default="2022-06-28",
        validation_alias="NOTION_VERSION",
    )
    ollama_base_url: str = Field(
        default="http://localhost:11434",
        validation_alias="OLLAMA_BASE_URL",
    )
    codex_bin: Path = Field(
        default=Path("/Applications/Codex.app/Contents/Resources/codex"),
        validation_alias="ERYZE_CODEX_BIN",
    )
    runtime_dir: Path = Field(
        default=Path(".eryzeos"),
        validation_alias="ERYZE_RUNTIME_DIR",
    )
    demo_project_name: str = Field(
        default="EryzeOS Demo",
        validation_alias="ERYZE_DEMO_PROJECT_NAME",
    )
    demo_workspace_path: Path = Field(
        default=Path.cwd(),
        validation_alias="ERYZE_DEMO_WORKSPACE_PATH",
    )
    slack_webhook_url: Optional[str] = Field(
        default=None,
        validation_alias="SLACK_WEBHOOK_URL",
    )
    slack_signing_secret: Optional[str] = Field(
        default=None,
        validation_alias="SLACK_SIGNING_SECRET",
    )

    @field_validator("notion_parent_page_id", mode="before")
    @classmethod
    def normalize_notion_parent(cls, value: object) -> str:
        raw = str(value).strip()
        match = _NOTION_ID_PATTERN.search(raw)
        if match is None:
            raise ValueError("NOTION_PARENT_PAGE_ID must be a 32-character Notion page id or URL")
        return match.group(1).lower()

    @field_validator("eryze_hq_page_id", mode="before")
    @classmethod
    def normalize_hq_page_id(cls, value: object) -> str:
        raw = str(value).strip()
        match = _NOTION_ID_PATTERN.search(raw)
        if match is None:
            raise ValueError("ERYZE_HQ_PAGE_ID must be a 32-character Notion page id or URL")
        return match.group(1).lower()

    @property
    def database_path(self) -> Path:
        return self.runtime_dir / "runtime.db"

    @property
    def artifacts_dir(self) -> Path:
        return self.runtime_dir / "artifacts"

    @property
    def sandboxes_dir(self) -> Path:
        return self.runtime_dir / "sandboxes"

    def ensure_runtime_directories(self) -> None:
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        self.sandboxes_dir.mkdir(parents=True, exist_ok=True)

    def startup_issues(self) -> list[str]:
        issues: list[str] = []
        if not self.notion_token.strip():
            issues.append("NOTION_TOKEN is required")
        if not self.codex_bin.exists():
            issues.append(f"Codex binary not found at {self.codex_bin}")
        return issues

    def validate_startup(self) -> None:
        issues = self.startup_issues()
        if issues:
            raise ValueError("; ".join(issues))
        self.ensure_runtime_directories()
