import os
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
        raw_candidate = self.root_dir / cleaned
        if raw_candidate.is_symlink():
            raise WorkspaceSecurityError(
                f"Workspace cannot be a symlink: {execution_id}"
            )
        candidate = raw_candidate.resolve()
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

        # Check every intermediate segment for symlinks to avoid alias escapes.
        current = workspace
        for part in rel.parts:
            if part in ("", "."):
                continue
            current = current / part
            if current.is_symlink():
                raise WorkspaceSecurityError(
                    f"Symlink is not allowed inside workspace: {relative_path}"
                )

        resolved = (workspace / rel).resolve()
        try:
            resolved.relative_to(workspace)
        except ValueError as exc:
            raise WorkspaceSecurityError(
                f"Path escapes workspace boundary: {relative_path}"
            ) from exc

        return resolved

    def _open_rel_fd(
        self,
        workspace: Path,
        rel: Path,
        flags: int,
        mode: int = 0o644,
        create_parents: bool = False,
    ) -> int:
        """Open a file relative to workspace using dir_fd (openat-style) when supported."""
        dir_flags = (
            os.O_RDONLY
            | getattr(os, "O_DIRECTORY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        current_fd = os.open(workspace, dir_flags)
        try:
            parts = [p for p in rel.parts if p not in ("", ".")]
            if not parts:
                raise WorkspaceSecurityError("Empty relative path")

            for parent in parts[:-1]:
                if create_parents:
                    try:
                        os.mkdir(parent, 0o755, dir_fd=current_fd)
                    except FileExistsError:
                        pass
                next_fd = os.open(parent, dir_flags, dir_fd=current_fd)
                os.close(current_fd)
                current_fd = next_fd

            leaf_flags = flags | getattr(os, "O_NOFOLLOW", 0)
            return os.open(parts[-1], leaf_flags, mode, dir_fd=current_fd)
        finally:
            os.close(current_fd)

    def write_file(
        self,
        execution_id: str,
        relative_path: str | Path,
        content: str,
    ) -> Path:
        target = self.resolve_path(execution_id, relative_path)
        if target.is_symlink():
            raise WorkspaceSecurityError(
                f"Cannot write to symlink inside workspace: {relative_path}"
            )

        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
        if os.open in os.supports_dir_fd:
            workspace = self.get_workspace(execution_id)
            rel = target.relative_to(workspace)
            fd = self._open_rel_fd(
                workspace,
                rel,
                flags=flags,
                mode=0o644,
                create_parents=True,
            )
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(target, flags, 0o644)

        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content)
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        return target

    def read_file(
        self,
        execution_id: str,
        relative_path: str | Path,
    ) -> str:
        target = self.resolve_path(execution_id, relative_path)
        if target.is_symlink():
            raise WorkspaceSecurityError(
                f"Cannot read symlink inside workspace: {relative_path}"
            )
        if not target.is_file():
            raise FileNotFoundError(
                f"File not found in workspace: {relative_path}"
            )

        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        if os.open in os.supports_dir_fd:
            workspace = self.get_workspace(execution_id)
            rel = target.relative_to(workspace)
            fd = self._open_rel_fd(workspace, rel, flags=flags)
        else:
            fd = os.open(target, flags)

        try:
            with os.fdopen(fd, "r", encoding="utf-8") as fh:
                return fh.read()
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise

    def delete_file(
        self,
        execution_id: str,
        relative_path: str | Path,
    ) -> None:
        self.resolve_path(execution_id, relative_path).unlink(missing_ok=True)

    def list_files(self, execution_id: str) -> list[str]:
        workspace = self.get_workspace(execution_id)
        files = [
            path.relative_to(workspace).as_posix()
            for path in workspace.rglob("*")
            if path.is_file() and not path.is_symlink()
        ]
        files.sort()
        return files

    def cleanup_workspace(self, execution_id: str) -> None:
        workspace = self.get_workspace(execution_id)
        if workspace.is_symlink():
            raise WorkspaceSecurityError(
                f"Cannot cleanup symlinked workspace: {execution_id}"
            )
        shutil.rmtree(workspace)
