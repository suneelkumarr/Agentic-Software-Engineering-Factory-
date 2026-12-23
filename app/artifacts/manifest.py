from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from app.schemas.task import utc_now
from app.workspaces.errors import WorkspaceSecurityError


@dataclass(frozen=True)
class ArtifactEntry:
    path: str
    size_bytes: int
    sha256: str
    created_at: datetime = field(default_factory=utc_now)
    artifact_type: str = "file"

    def __post_init__(self) -> None:
        if not isinstance(self.path, str) or not self.path.strip():
            raise ValueError("Artifact path must be a non-empty string")
        if not isinstance(self.size_bytes, int) or isinstance(
            self.size_bytes, bool
        ):
            raise TypeError("size_bytes must be an integer")
        if self.size_bytes < 0:
            raise ValueError("size_bytes cannot be negative")
        if (
            not isinstance(self.sha256, str)
            or len(self.sha256) != 64
            or not all(ch in "0123456789abcdefABCDEF" for ch in self.sha256)
        ):
            raise ValueError("sha256 must be a 64-character hex digest")
        if not isinstance(self.artifact_type, str) or not self.artifact_type.strip():
            raise ValueError("artifact_type must be a non-empty string")

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "created_at": self.created_at.isoformat(),
            "artifact_type": self.artifact_type,
        }


@dataclass
class ArtifactManifest:
    execution_id: str
    workspace_path: str
    artifacts: list[ArtifactEntry] = field(default_factory=list)
    generated_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if not isinstance(self.execution_id, str) or not self.execution_id.strip():
            raise ValueError("execution_id must be a non-empty string")
        if not isinstance(self.workspace_path, str) or not self.workspace_path.strip():
            raise ValueError("workspace_path must be a non-empty string")
        if not isinstance(self.artifacts, list) or not all(
            isinstance(item, ArtifactEntry) for item in self.artifacts
        ):
            raise TypeError("artifacts must be a list of ArtifactEntry")

    @staticmethod
    def _hash_file(file_path: Path) -> str:
        digest = hashlib.sha256()
        with file_path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(8192), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @classmethod
    def collect_from_workspace(
        cls,
        execution_id: str,
        workspace_path: str | Path,
        exclude_names: set[str] | None = None,
    ) -> "ArtifactManifest":
        raw_root = Path(workspace_path)
        if raw_root.is_symlink():
            raise WorkspaceSecurityError(
                f"Workspace path cannot be a symlink: {workspace_path}"
            )
        root = raw_root.resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"Workspace directory not found: {root}")

        excluded = exclude_names or {"artifact_manifest.json"}
        entries: list[ArtifactEntry] = []

        for file_path in sorted(root.rglob("*")):
            if file_path.is_symlink():
                raise WorkspaceSecurityError(
                    f"Symlinks are not allowed in workspace artifacts: {file_path}"
                )

            if not file_path.is_file():
                continue

            resolved_file = file_path.resolve()
            try:
                resolved_file.relative_to(root)
            except ValueError as exc:
                raise WorkspaceSecurityError(
                    f"Artifact resolves outside workspace boundary: {file_path}"
                ) from exc

            rel = file_path.relative_to(root).as_posix()
            if file_path.name in excluded or rel in excluded:
                continue

            entries.append(
                ArtifactEntry(
                    path=rel,
                    size_bytes=file_path.stat().st_size,
                    sha256=cls._hash_file(file_path),
                )
            )

        return cls(
            execution_id=execution_id,
            workspace_path=str(root),
            artifacts=entries,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "execution_id": self.execution_id,
            "workspace_path": self.workspace_path,
            "generated_at": self.generated_at.isoformat(),
            "artifact_count": len(self.artifacts),
            "artifacts": [artifact.to_dict() for artifact in self.artifacts],
        }

    def save(self, manifest_path: str | Path | None = None) -> Path:
        raw_root = Path(self.workspace_path)
        if raw_root.is_symlink():
            raise WorkspaceSecurityError(
                f"Workspace path cannot be a symlink: {self.workspace_path}"
            )
        root = raw_root.resolve()

        if manifest_path is None:
            lexical_target = root / "artifact_manifest.json"
        else:
            candidate = Path(manifest_path)
            lexical_target = (
                candidate if candidate.is_absolute() else (root / candidate)
            )

        # Check lexical path components for symlinks before resolving.
        try:
            rel_parts = lexical_target.relative_to(root).parts
        except ValueError as exc:
            raise WorkspaceSecurityError(
                f"Manifest path escapes workspace boundary: {manifest_path}"
            ) from exc

        current = root
        for part in rel_parts:
            if part in ("", "."):
                continue
            if part == "..":
                raise WorkspaceSecurityError(
                    f"Manifest path escapes workspace boundary: {manifest_path}"
                )
            current = current / part
            if current.is_symlink():
                raise WorkspaceSecurityError(
                    f"Manifest path cannot traverse or target a symlink: {current}"
                )

        target = lexical_target.resolve()
        try:
            target.relative_to(root)
        except ValueError as exc:
            raise WorkspaceSecurityError(
                f"Manifest path escapes workspace boundary: {manifest_path}"
            ) from exc

        target.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(target, flags, 0o644)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(self.to_dict(), indent=2))
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        return target
