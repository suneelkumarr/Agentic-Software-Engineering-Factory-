from pathlib import Path

import pytest

from app.agents.developer import DeveloperAgent
from app.agents.registry import AgentRegistry
from app.orchestrator.engine import Orchestrator
from app.schemas.task import AgentResult, TaskRequest, TaskStatus
from app.workspaces import (
    LocalWorkspaceManager,
    WorkspaceAlreadyExistsError,
    WorkspaceNotFoundError,
    WorkspaceSecurityError,
)


def test_create_get_and_cleanup_workspace(tmp_path):
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")

    ws = manager.create_workspace("execution-001")
    assert ws.is_dir()
    assert manager.workspace_exists("execution-001") is True
    assert manager.get_workspace("execution-001") == ws

    manager.cleanup_workspace("execution-001")
    assert manager.workspace_exists("execution-001") is False

    with pytest.raises(WorkspaceNotFoundError):
        manager.get_workspace("execution-001")


def test_create_duplicate_workspace_raises(tmp_path):
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")
    manager.create_workspace("execution-001")

    with pytest.raises(WorkspaceAlreadyExistsError):
        manager.create_workspace("execution-001")


def test_write_read_and_list_files_inside_workspace(tmp_path):
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")
    manager.create_workspace("execution-001")

    manager.write_file("execution-001", "src/main.py", "print('hello')\n")
    manager.write_file("execution-001", "README.md", "# Docs\n")

    assert manager.read_file("execution-001", "src/main.py") == "print('hello')\n"
    assert manager.list_files("execution-001") == ["README.md", "src/main.py"]


@pytest.mark.parametrize(
    "bad_path",
    [
        "../outside.txt",
        "subdir/../../escape.txt",
        str(Path("/etc/passwd").resolve()),
    ],
)
def test_resolve_path_blocks_traversal_and_absolute_paths(tmp_path, bad_path):
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")
    manager.create_workspace("execution-001")

    with pytest.raises(WorkspaceSecurityError):
        manager.resolve_path("execution-001", bad_path)


@pytest.mark.parametrize("bad_id", ["../escape", "a/b", "a\\b", ""])
def test_invalid_execution_id_is_rejected(tmp_path, bad_id):
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")

    with pytest.raises((WorkspaceSecurityError, ValueError)):
        manager.create_workspace(bad_id)

    with pytest.raises((WorkspaceSecurityError, ValueError)):
        manager.cleanup_workspace(bad_id)


def test_orchestrator_provisions_isolated_workspace_for_agent(tmp_path):
    class ArtifactAgent(DeveloperAgent):
        def execute(self, task, context):
            assert context.workspace_path is not None
            ws = Path(context.workspace_path)
            (ws / "output.txt").write_text("generated code", encoding="utf-8")
            return AgentResult(
                status=TaskStatus.DONE,
                output={"file": "output.txt"},
            )

    registry = AgentRegistry()
    registry.register(ArtifactAgent())
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")
    orchestrator = Orchestrator(registry, workspace_manager=manager)

    result = orchestrator.execute(TaskRequest("Generate file", "developer"))

    assert result.status == TaskStatus.DONE
    assert result.workspace_path is not None
    assert Path(result.workspace_path).name == result.execution_id
    assert (Path(result.workspace_path) / "output.txt").read_text(
        encoding="utf-8"
    ) == "generated code"
    assert len(result.artifacts) == 1
    assert result.artifacts[0]["path"] == "output.txt"
