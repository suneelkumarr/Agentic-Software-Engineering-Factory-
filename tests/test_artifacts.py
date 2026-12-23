import hashlib
import json
from pathlib import Path

import pytest

from app.artifacts import ArtifactEntry, ArtifactManifest
from app.workspaces import LocalWorkspaceManager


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
        ArtifactManifest(execution_id="", workspace_path="/tmp/ws")

    with pytest.raises(TypeError):
        ArtifactManifest(
            execution_id="exec-1",
            workspace_path="/tmp/ws",
            artifacts=["not-an-entry"],  # type: ignore[list-item]
        )
