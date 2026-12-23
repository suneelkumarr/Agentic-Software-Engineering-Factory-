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