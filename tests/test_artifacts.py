import hashlib
import json
from pathlib import Path

import pytest

from app.artifacts import ArtifactEntry, ArtifactManifest
from app.workspaces import LocalWorkspaceManager, WorkspaceSecurityError


def test_collect_from_workspace_records_hashes_and_sizes(tmp_path):
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")
    ws = manager.create_workspace("execution-001")

    manager.write_file("execution-001", "b.txt", "second")
    manager.write_file("execution-001", "nested/a.py", "print(1)\n")

    manifest = ArtifactManifest.collect_from_workspace("execution-001", ws)

    assert manifest.execution_id == "execution-001"
    assert len(manifest.artifacts) == 2

    # Deterministic sorted order by path
    assert [a.path for a in manifest.artifacts] == ["b.txt", "nested/a.py"]

    expected_hash = hashlib.sha256(b"second").hexdigest()
    assert manifest.artifacts[0].size_bytes == 6
    assert manifest.artifacts[0].sha256 == expected_hash


def test_manifest_save_writes_json_and_is_excluded_from_recollection(tmp_path):
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")
    ws = manager.create_workspace("execution-002")
    manager.write_file("execution-002", "app.py", "x = 42\n")

    manifest = ArtifactManifest.collect_from_workspace("execution-002", ws)
    saved_path = manifest.save()

    assert saved_path == Path(ws) / "artifact_manifest.json"
    data = json.loads(saved_path.read_text(encoding="utf-8"))
    assert data["execution_id"] == "execution-002"
    assert data["artifact_count"] == 1
    assert data["artifacts"][0]["path"] == "app.py"

    # Re-collecting skips artifact_manifest.json by default
    recollected = ArtifactManifest.collect_from_workspace("execution-002", ws)
    assert [a.path for a in recollected.artifacts] == ["app.py"]


def test_collect_from_missing_workspace_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        ArtifactManifest.collect_from_workspace(
            "missing", tmp_path / "does-not-exist"
        )


def test_artifact_metadata_validation():
    with pytest.raises(ValueError):
        ArtifactEntry(path="", size_bytes=10, sha256="a" * 64)

    with pytest.raises(ValueError):
        ArtifactEntry(path="a.txt", size_bytes=-1, sha256="a" * 64)

    with pytest.raises(ValueError):
        ArtifactEntry(path="a.txt", size_bytes=10, sha256="short")

    with pytest.raises(ValueError):
        ArtifactEntry(path="a.txt", size_bytes=10, sha256="z" * 64)

    with pytest.raises(ValueError):
        ArtifactManifest(execution_id="", workspace_path="/tmp/ws")

    with pytest.raises(TypeError):
        ArtifactManifest(
            execution_id="exec-1",
            workspace_path="/tmp/ws",
            artifacts=["not-an-entry"],  # type: ignore[list-item]
        )


def test_manifest_save_rejects_path_outside_workspace(tmp_path):
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")
    ws = manager.create_workspace("execution-003")
    manifest = ArtifactManifest.collect_from_workspace("execution-003", ws)

    with pytest.raises(WorkspaceSecurityError):
        manifest.save(tmp_path / "outside_manifest.json")

    with pytest.raises(WorkspaceSecurityError):
        manifest.save("../outside_manifest.json")


def test_collect_from_workspace_rejects_escaping_symlink(tmp_path):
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
        ArtifactManifest.collect_from_workspace("execution-sym", ws)


def test_collect_from_workspace_rejects_internal_symlink(tmp_path):
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")
    ws = manager.create_workspace("execution-int-sym")
    real_file = manager.write_file("execution-int-sym", "real.txt", "data")
    link_path = ws / "alias.txt"

    try:
        link_path.symlink_to(real_file)
    except OSError:
        pytest.skip("Symlink creation requires elevated privileges on this host")

    with pytest.raises(WorkspaceSecurityError):
        ArtifactManifest.collect_from_workspace("execution-int-sym", ws)


def test_manifest_save_rejects_symlink_target_before_resolve(tmp_path):
    manager = LocalWorkspaceManager(root_dir=tmp_path / "workspaces")
    ws = manager.create_workspace("execution-save-sym")
    target_file = manager.write_file("execution-save-sym", "real.json", "{}")
    manifest = ArtifactManifest.collect_from_workspace("execution-save-sym", ws)

    link_path = ws / "manifest_link.json"
    try:
        link_path.symlink_to(target_file)
    except OSError:
        pytest.skip("Symlink creation requires elevated privileges on this host")

    with pytest.raises(WorkspaceSecurityError):
        manifest.save("manifest_link.json")
