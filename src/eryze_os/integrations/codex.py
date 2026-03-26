from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import uuid
from pathlib import Path

from eryze_os.runtime.models import BuilderRequest, BuilderResult, BuilderSession


class CodexClient:
    SESSION_FILE_NAME = "builder-session.json"

    def __init__(self, codex_bin: Path, sandboxes_dir: Path) -> None:
        self.codex_bin = codex_bin
        self.sandboxes_dir = sandboxes_dir

    def run_builder(self, request: BuilderRequest, run_artifacts_dir: Path) -> BuilderResult:
        workspace_path = Path(request.workspace_path).expanduser().resolve()
        if not workspace_path.exists():
            raise FileNotFoundError(f"Workspace path does not exist: {workspace_path}")

        run_artifacts_dir = run_artifacts_dir.resolve()
        sandbox_root = (self.sandboxes_dir / f"sandbox-{uuid.uuid4().hex}").resolve()
        sandbox_workspace = (sandbox_root / "workspace").resolve()
        ignored_names = {
            self.sandboxes_dir.parent.name,
            ".venv",
            "__pycache__",
            ".pytest_cache",
            ".mypy_cache",
        }
        shutil.copytree(
            workspace_path,
            sandbox_workspace,
            ignore=shutil.ignore_patterns(*sorted(ignored_names)),
        )
        self._ensure_git_baseline(sandbox_workspace)

        run_artifacts_dir.mkdir(parents=True, exist_ok=True)
        transcript_path = (run_artifacts_dir / "codex-transcript.jsonl").resolve()
        last_message_path = (run_artifacts_dir / "codex-last-message.txt").resolve()
        patch_path = (run_artifacts_dir / "builder.patch").resolve()

        prompt = self._build_prompt(request)
        session = BuilderSession(
            sandbox_root=str(sandbox_root),
            sandbox_workspace=str(sandbox_workspace),
            transcript_path=str(transcript_path),
            last_message_path=str(last_message_path),
            patch_path=str(patch_path),
            workspace_path=str(workspace_path),
            prompt=prompt,
        )
        self._write_session_manifest(run_artifacts_dir, session)
        command = [
            str(self.codex_bin),
            "exec",
            "--cd",
            str(sandbox_workspace),
            "--skip-git-repo-check",
            "--json",
            "-o",
            str(last_message_path),
            "--full-auto",
            prompt,
        ]
        result = subprocess.run(
            command,
            cwd=sandbox_workspace,
            capture_output=True,
            text=True,
            check=False,
        )
        transcript_path.write_text(result.stdout + result.stderr, encoding="utf-8")
        if result.returncode != 0:
            raise RuntimeError(
                f"Codex builder failed with exit code {result.returncode}. Transcript: {transcript_path}"
            )

        return self._build_result_from_session(session)

    def builder_run_active(self, run_artifacts_dir: Path) -> bool:
        session = self._load_session_manifest(run_artifacts_dir)
        if session is None:
            return False
        process_list = subprocess.run(
            ["ps", "-Ao", "command"],
            capture_output=True,
            text=True,
            check=True,
        )
        return any(
            str(self.codex_bin) in line
            and " exec " in line
            and session.sandbox_workspace in line
            for line in process_list.stdout.splitlines()
        )

    def recover_builder(self, run_artifacts_dir: Path) -> BuilderResult | None:
        session = self._load_session_manifest(run_artifacts_dir)
        if session is None:
            return None
        if self.builder_run_active(run_artifacts_dir):
            return None
        sandbox_workspace = Path(session.sandbox_workspace)
        if not sandbox_workspace.exists():
            return None
        try:
            return self._build_result_from_session(
                session,
                recovery_message="Recovered builder patch from persisted sandbox session",
            )
        except subprocess.CalledProcessError:
            return None

    def apply_patch(self, workspace_path: str, patch_path: str) -> None:
        target = Path(workspace_path).expanduser().resolve()
        subprocess.run(
            ["git", "apply", "--reject", "--whitespace=nowarn", patch_path],
            cwd=target,
            capture_output=True,
            text=True,
            check=True,
        )

    @staticmethod
    def payload_digest(patch_path: str, target_workspace: str, action_type: str) -> str:
        patch_bytes = Path(patch_path).read_bytes()
        digest = hashlib.sha256()
        digest.update(action_type.encode("utf-8"))
        digest.update(target_workspace.encode("utf-8"))
        digest.update(patch_bytes)
        return digest.hexdigest()

    @staticmethod
    def _build_prompt(request: BuilderRequest) -> str:
        return (
            "Implement the requested task within the provided workspace.\n"
            f"Task prompt:\n{request.task_prompt}\n\n"
            f"Constraints:\n- " + "\n- ".join(request.constraints or ["None"]) + "\n\n"
            f"Acceptance criteria:\n- "
            + "\n- ".join(request.acceptance_criteria or ["None"])
            + "\n\nAllowed paths:\n- "
            + "\n- ".join(request.allowed_paths or ["."])
            + "\nReturn a concise final summary."
        )

    @classmethod
    def _session_manifest_path(cls, run_artifacts_dir: Path) -> Path:
        return run_artifacts_dir / cls.SESSION_FILE_NAME

    @classmethod
    def _load_session_manifest(cls, run_artifacts_dir: Path) -> BuilderSession | None:
        session_path = cls._session_manifest_path(run_artifacts_dir)
        if not session_path.exists():
            return None
        return BuilderSession.model_validate_json(session_path.read_text(encoding="utf-8"))

    @classmethod
    def _write_session_manifest(cls, run_artifacts_dir: Path, session: BuilderSession) -> None:
        cls._session_manifest_path(run_artifacts_dir).write_text(
            session.model_dump_json(indent=2),
            encoding="utf-8",
        )

    def _build_result_from_session(
        self,
        session: BuilderSession,
        recovery_message: str | None = None,
    ) -> BuilderResult:
        sandbox_workspace = Path(session.sandbox_workspace)
        subprocess.run(
            ["git", "add", "-A"],
            cwd=sandbox_workspace,
            check=True,
            capture_output=True,
            text=True,
        )
        diff_result = subprocess.run(
            ["git", "diff", "--cached", "--binary", "HEAD"],
            cwd=sandbox_workspace,
            capture_output=True,
            text=True,
            check=True,
        )
        patch_path = Path(session.patch_path)
        patch_path.write_text(diff_result.stdout, encoding="utf-8")
        files_result = subprocess.run(
            ["git", "diff", "--cached", "--name-only", "HEAD"],
            cwd=sandbox_workspace,
            capture_output=True,
            text=True,
            check=True,
        )
        changed_files = [
            line.strip() for line in files_result.stdout.splitlines() if line.strip()
        ]
        transcript_path = Path(session.transcript_path)
        if recovery_message is not None and not transcript_path.exists():
            transcript_path.write_text(
                json.dumps(
                    {
                        "event": "builder_recovered",
                        "sandbox_workspace": session.sandbox_workspace,
                        "changed_files": changed_files,
                    }
                )
                + "\n",
                encoding="utf-8",
            )
        last_message_path = Path(session.last_message_path)
        if recovery_message is not None and not last_message_path.exists():
            last_message_path.write_text(recovery_message, encoding="utf-8")
        risk_flags: list[str] = []
        if recovery_message is not None:
            risk_flags.append("recovered_session")
        if not changed_files:
            risk_flags.append("empty_patch")
        return BuilderResult(
            last_message=last_message_path.read_text(encoding="utf-8").strip()
            if last_message_path.exists()
            else (recovery_message or ""),
            transcript_path=str(transcript_path),
            patch_path=str(patch_path),
            changed_files=changed_files,
            risk_flags=risk_flags,
        )

    @staticmethod
    def _ensure_git_baseline(workspace: Path) -> None:
        if not (workspace / ".git").exists():
            subprocess.run(["git", "init"], cwd=workspace, check=True, capture_output=True, text=True)
        subprocess.run(
            ["git", "config", "user.email", "builder@eryze.local"],
            cwd=workspace,
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "Eryze Builder"],
            cwd=workspace,
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(["git", "add", "-A"], cwd=workspace, check=True, capture_output=True, text=True)
        head_result = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=workspace,
            check=False,
            capture_output=True,
            text=True,
        )
        status_result = subprocess.run(
            ["git", "status", "--short"],
            cwd=workspace,
            check=True,
            capture_output=True,
            text=True,
        )
        if status_result.stdout.strip() or head_result.returncode != 0:
            subprocess.run(
                ["git", "commit", "--allow-empty", "-m", "chore: sandbox baseline"],
                cwd=workspace,
                check=True,
                capture_output=True,
                text=True,
            )
