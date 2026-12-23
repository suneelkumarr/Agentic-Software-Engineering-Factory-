from pathlib import Path
import shutil

from app.workspaces.base import WorkspaceManager
from app.workspaces.errors import (
    WorkspaceAlreadyExistsError,
    WorkspaceNotFoundError,
    WorkspaceSecurityError,
)


class LocalWorkspaceManager(WorkspaceManager):
    """Local filesystem implementation of isolated execution workspaces."""

    def __init__(self, root_dir: str | Path = "workspaces") -> None:
        self.root_dir = Path(root_dir).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _validate_execution_id(execution_id: str) -> str:
        if not isinstance(execution_id, str):
            raise TypeError("execution_id must be a string")
        cleaned = execution_id.strip()
        if not cleaned:
            raise ValueError("execution_id cannot be empty")
        if (
            cleaned in {".", ".."}
            or "/" in cleaned
            or "\\" in cleaned
            or ".." in cleaned
            or Path(cleaned).is_absolute()
        ):
            raise WorkspaceSecurityError(
                f"Invalid execution_id for workspace: {execution_id}"
            )
        return cleaned

    def _workspace_dir(self, execution_id: str) -> Path:
        cleaned = self._validate_execution_id(execution_id)
        candidate = (self.root_dir / cleaned).resolve()
        if candidate.parent != self.root_dir:
            raise WorkspaceSecurityError(
                f"Workspace escapes root_dir: {execution_id}"
            )
        return candidate

    def create_workspace(self, execution_id: str) -> Path:
        workspace = self._workspace_dir(execution_id)
        if workspace.exists():
            raise WorkspaceAlreadyExistsError(
                f"Workspace already exists: {execution_id}"
            )
        workspace.mkdir(parents=True, exist_ok=False)
        return workspace

    def get_workspace(self, execution_id: str) -> Path:
        workspace = self._workspace_dir(execution_id)
        if not workspace.is_dir():
            raise WorkspaceNotFoundError(
                f"Workspace not found: {execution_id}"
            )
        return workspace

    def workspace_exists(self, execution_id: str) -> bool:
        workspace = self._workspace_dir(execution_id)
        return workspace.is_dir()

    def resolve_path(
        self,
        execution_id: str,
        relative_path: str | Path,
    ) -> Path:
        workspace = self.get_workspace(execution_id)
        rel = Path(relative_path)
        if rel.is_absolute():
            raise WorkspaceSecurityError(
                f"Absolute paths are not allowed inside workspace: {relative_path}"
            )

        resolved = (workspace / rel).resolve()
        try:
            resolved.relative_to(workspace)
        except ValueError as exc:
            raise WorkspaceSecurityError(
                f"Path escapes workspace boundary: {relative_path}"
            ) from exc

        return resolved

    def write_file(
        self,
        execution_id: str,
        relative_path: str | Path,
        content: str,
    ) -> Path:
        target = self.resolve_path(execution_id, relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def read_file(
        self,
        execution_id: str,
        relative_path: str | Path,
    ) -> str:
        target = self.resolve_path(execution_id, relative_path)
        if not target.is_file():
            raise FileNotFoundError(
                f"File not found in workspace: {relative_path}"
            )
        return target.read_text(encoding="utf-8")

    def list_files(self, execution_id: str) -> list[str]:
        workspace = self.get_workspace(execution_id)
        files = [
            path.relative_to(workspace).as_posix()
            for path in workspace.rglob("*")
            if path.is_file()
        ]
        files.sort()
        return files

    def cleanup_workspace(self, execution_id: str) -> None:
        workspace = self.get_workspace(execution_id)
        shutil.rmtree(workspace)
