from concurrent.futures import ThreadPoolExecutor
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


def test_delete_file_stays_inside_the_workspace(tmp_path):
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")
    manager.create_workspace("execution-001")
    outside = tmp_path / "workspaces" / "keep.txt"
    outside.write_text("important", encoding="utf-8")
    manager.write_file("execution-001", "old.py", "x = 1\n")

    manager.delete_file("execution-001", "old.py")
    manager.delete_file("execution-001", "old.py")
    assert manager.list_files("execution-001") == []

    with pytest.raises(WorkspaceSecurityError):
        manager.delete_file("execution-001", "../keep.txt")
    assert outside.exists()


@pytest.mark.parametrize("bad_id", [".", "..", "../escape", "a/b", "a\\b", ""])
def test_invalid_execution_id_is_rejected(tmp_path, bad_id):
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")

    with pytest.raises((WorkspaceSecurityError, ValueError)):
        manager.create_workspace(bad_id)

    with pytest.raises((WorkspaceSecurityError, ValueError)):
        manager.cleanup_workspace(bad_id)

    assert manager.root_dir.exists()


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


def test_concurrent_executions_get_different_workspaces(tmp_path):
    registry = AgentRegistry()
    registry.register(DeveloperAgent())
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")
    orchestrator = Orchestrator(registry, workspace_manager=manager)

    def run_task(idx: int):
        return orchestrator.execute(TaskRequest(f"Task {idx}", "developer"))

    with ThreadPoolExecutor(max_workers=2) as pool:
        r1, r2 = list(pool.map(run_task, [1, 2]))

    assert r1.workspace_path is not None
    assert r2.workspace_path is not None
    assert r1.workspace_path != r2.workspace_path
    assert Path(r1.workspace_path).is_dir()
    assert Path(r2.workspace_path).is_dir()


def test_workspace_retained_on_agent_failure(tmp_path):
    class FailingAgent(DeveloperAgent):
        def execute(self, task, context):
            assert context.workspace_path is not None
            (context.workspace_path / "debug.log").write_text(
                "partial work", encoding="utf-8"
            )
            raise RuntimeError("Agent crashed")

    registry = AgentRegistry()
    registry.register(FailingAgent())
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")
    orchestrator = Orchestrator(registry, workspace_manager=manager)

    result = orchestrator.execute(TaskRequest("Fail after write", "developer"))

    assert result.status == TaskStatus.FAILED
    assert result.workspace_path is not None
    ws = Path(result.workspace_path)
    assert ws.is_dir()
    assert (ws / "debug.log").read_text(encoding="utf-8") == "partial work"


def test_missing_agent_does_not_create_workspace(tmp_path):
    registry = AgentRegistry()
    registry.register(DeveloperAgent())
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")
    orchestrator = Orchestrator(registry, workspace_manager=manager)

    result = orchestrator.execute(TaskRequest("Unknown agent", "security"))

    assert result.status == TaskStatus.BLOCKED
    assert result.workspace_path is None
    assert list(manager.root_dir.iterdir()) == []


def test_symlink_pointing_outside_workspace_is_rejected(tmp_path):
    outside_file = tmp_path / "secret.txt"
    outside_file.write_text("top-secret", encoding="utf-8")

    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")
    ws = manager.create_workspace("execution-sym")
    link_path = ws / "leak.txt"

    try:
        link_path.symlink_to(outside_file)
    except OSError:
        pytest.skip("Symlink creation requires elevated privileges on this host")

    with pytest.raises(WorkspaceSecurityError):
        manager.resolve_path("execution-sym", "leak.txt")


def test_symlink_alias_targeting_another_workspace_is_rejected(tmp_path):
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")
    ws1 = manager.create_workspace("execution-001")
    manager.write_file("execution-001", "keep.txt", "important")

    alias = manager.root_dir / "execution-002"
    try:
        alias.symlink_to(ws1, target_is_directory=True)
    except OSError:
        pytest.skip("Symlink creation requires elevated privileges on this host")

    with pytest.raises(WorkspaceSecurityError):
        manager.get_workspace("execution-002")

    with pytest.raises(WorkspaceSecurityError):
        manager.cleanup_workspace("execution-002")

    assert ws1.is_dir()
    assert manager.read_file("execution-001", "keep.txt") == "important"
