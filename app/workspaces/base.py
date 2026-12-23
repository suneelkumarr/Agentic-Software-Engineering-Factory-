from abc import ABC, abstractmethod
from pathlib import Path

class WorkspaceManager(ABC):

    @abstractmethod
    def create_workspace(
        self,
        execution_id: str,
    ) -> Path:
        raise NotImplementedError

    @abstractmethod
    def get_workspace(
        self,
        execution_id: str,
    ) -> Path:
        raise NotImplementedError

    @abstractmethod
    def cleanup_workspace(
        self,
        execution_id: str,
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    def write_file(
        self,
        execution_id: str,
        relative_path: str | Path,
        content: str,
    ) -> Path:
        """Write a file, refusing any path that leaves the workspace."""
        raise NotImplementedError

    @abstractmethod
    def delete_file(
        self,
        execution_id: str,
        relative_path: str | Path,
    ) -> None:
        """Delete a file if it exists, with the same path rules."""
        raise NotImplementedError
