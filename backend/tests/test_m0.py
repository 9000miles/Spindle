from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

import spindle.proposals as proposals_module
from spindle.app import create_app
from spindle.config import Settings
from spindle.framework import validate_framework
from spindle.storage import new_id, now_iso, slugify


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    return tmp_path / "workspace"


@pytest.fixture()
def client(workspace: Path) -> TestClient:
    app = create_app(Settings(workspace=workspace, token="test-token"))
    with TestClient(app) as test_client:
        response = test_client.post(
            "/api/auth/bootstrap",
            headers={"Authorization": "Bearer test-token"},
        )
        assert response.status_code == 200
        yield test_client


def _create_project(client: TestClient, name: str = "Demo Docs", project_id: str = "demo") -> dict:
    response = client.post("/api/projects", json={"name": name, "id": project_id})
    assert response.status_code == 201, response.text
    return response.json()


def _propose_and_apply(client: TestClient, project_id: str = "demo") -> dict:
    response = client.post(f"/api/projects/{project_id}/framework/propose")
    assert response.status_code == 200, response.text
    proposal = response.json()
    assert proposal["status"] == "pending"
    approved = client.post(f"/api/proposals/{proposal['id']}/approve", json={})
    assert approved.status_code == 200, approved.text
    return approved.json()


def test_health_and_auth(client: TestClient) -> None:
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/auth/session").status_code == 200
    assert client.get("/api/projects").status_code == 200
    client.cookies.clear()
    assert client.get("/api/projects").status_code == 401
    assert client.get("/api/auth/session").status_code == 401
    assert client.post("/api/auth/bootstrap").status_code == 401
    assert (
        client.post(
            "/api/auth/bootstrap",
            headers={"Authorization": "Bearer wrong-token"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/bootstrap",
            json={"token": "test-token"},
        ).status_code
        == 200
    )
    assert client.get("/api/projects").status_code == 200


def test_create_project_and_framework_flow(client: TestClient, workspace: Path) -> None:
    project = _create_project(client)
    assert project["framework_status"] == "missing"

    proposal = client.post("/api/projects/demo/framework/propose").json()
    assert proposal["type"] == "framework_create"
    assert proposal["status"] == "pending"
    payload = proposal["payload"]
    paths = {item["path"] for item in payload["files"]}
    assert ".spindle/project.yaml" in paths
    assert ".spindle/roles/commander/role.yaml" in paths
    assert ".spindle/roles/executor/role.yaml" in paths
    assert ".spindle/roles/checker/role.yaml" in paths

    approved = client.post(f"/api/proposals/{proposal['id']}/approve", json={})
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "applied"

    root = workspace / "projects" / "demo"
    assert (root / ".spindle" / "project.yaml").is_file()
    assert (root / "docs").is_dir()
    result = validate_framework(root, expected_id="demo")
    assert result.status == "valid", result.errors

    organization = client.get("/api/projects/demo/organization").json()
    assert organization["status"] == "valid"
    assert {role["id"] for role in organization["roles"]} == {
        "commander",
        "executor",
        "checker",
    }
    assert client.get("/api/projects/demo").json()["framework_status"] == "valid"


def test_framework_proposal_is_idempotent(client: TestClient) -> None:
    _create_project(client)
    first = client.post("/api/projects/demo/framework/propose").json()
    second = client.post("/api/projects/demo/framework/propose").json()
    assert first["id"] == second["id"]


def test_proposal_edit_rejects_escaping_path(client: TestClient) -> None:
    _create_project(client)
    proposal = client.post("/api/projects/demo/framework/propose").json()
    payload = proposal["payload"]
    payload["files"].append({"path": "../outside.txt", "content": "no"})
    response = client.patch(f"/api/proposals/{proposal['id']}", json={"payload": payload})
    assert response.status_code == 400


def test_attach_existing_directory_keeps_it_untouched(client: TestClient, tmp_path: Path) -> None:
    existing = tmp_path / "legacy"
    existing.mkdir()
    (existing / "README.md").write_text("# Legacy\n", encoding="utf-8")

    response = client.post("/api/projects/attach", json={"path": str(existing), "id": "legacy"})
    assert response.status_code == 200, response.text
    assert response.json()["framework_status"] == "missing"
    assert not (existing / ".spindle").exists()

    again = client.post("/api/projects/attach", json={"path": str(existing)})
    assert again.status_code == 200
    assert again.json()["id"] == "legacy"


def test_attach_rejects_id_conflict(client: TestClient, tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    assert client.post("/api/projects/attach", json={"path": str(first), "id": "same"}).status_code == 200
    response = client.post("/api/projects/attach", json={"path": str(second), "id": "same"})
    assert response.status_code == 400


def test_invalid_role_reports_to_is_detected(client: TestClient, workspace: Path) -> None:
    _create_project(client)
    _propose_and_apply(client)
    role_path = workspace / "projects" / "demo" / ".spindle" / "roles" / "executor" / "role.yaml"
    role = yaml.safe_load(role_path.read_text(encoding="utf-8"))
    role["reports_to"] = "commander"
    role_path.write_text(yaml.safe_dump(role, allow_unicode=True, sort_keys=False), encoding="utf-8")
    framework = client.get("/api/projects/demo/framework").json()
    assert framework["status"] == "invalid"
    assert any("reports_to" in error for error in framework["errors"])


def test_malformed_reports_to_does_not_crash_validation(client: TestClient, workspace: Path) -> None:
    _create_project(client)
    _propose_and_apply(client)
    org_path = workspace / "projects" / "demo" / ".spindle" / "organization.yaml"
    organization = yaml.safe_load(org_path.read_text(encoding="utf-8"))
    organization["roles"][1]["reports_to"] = ["commander"]
    org_path.write_text(
        yaml.safe_dump(organization, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    response = client.get("/api/projects/demo/framework")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "invalid"
    assert any("reports_to" in error for error in response.json()["errors"])


def test_repair_proposal_backs_up_invalid_framework(client: TestClient, workspace: Path) -> None:
    project = _create_project(client)
    root = workspace / "projects" / project["id"]
    spindle = root / ".spindle"
    spindle.mkdir()
    (spindle / "project.yaml").write_text(
        "spindle_version: 1\nid: demo\nname: Broken\nartifact_roots: {}\n",
        encoding="utf-8",
    )
    proposal = client.post("/api/projects/demo/framework/propose").json()
    assert proposal["type"] == "framework_repair"
    approved = client.post(f"/api/proposals/{proposal['id']}/approve", json={}).json()
    assert approved["status"] == "applied"
    backups = list((spindle / "runtime" / "backups").glob("*"))
    assert backups
    assert (backups[0] / "project.yaml").is_file()
    assert client.get("/api/projects/demo/framework").json()["status"] == "valid"


def test_failed_backup_rolls_back_framework(client: TestClient, workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _create_project(client)
    _propose_and_apply(client)
    root = workspace / "projects" / "demo"
    spindle = root / ".spindle"
    runtime = spindle / "runtime"
    runtime.mkdir(exist_ok=True)
    (runtime / "marker.txt").write_text("keep", encoding="utf-8")

    files = []
    for path in spindle.rglob("*"):
        if path.is_file() and "runtime" not in path.relative_to(spindle).parts:
            files.append(
                {
                    "path": path.relative_to(root).as_posix(),
                    "content": path.read_text(encoding="utf-8"),
                }
            )
    files.append({"path": ".spindle/extra.txt", "content": "temporary"})
    payload = {
        "rationale": "rollback test",
        "artifact_roots": {"docs": "docs/"},
        "gitignore_entry": ".spindle/runtime/",
        "files": files,
    }
    db = client.app.state.db
    proposal = db.create_proposal(
        {
            "id": new_id("prop"),
            "project_id": "demo",
            "type": "framework_repair",
            "payload": payload,
            "diff": "",
            "status": "pending",
            "created_at": now_iso(),
        }
    )

    def fail_backup(self, target: Path, snapshot: Path) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(proposals_module.ProposalService, "_persist_backup", fail_backup)
    result = client.app.state.proposals.approve(proposal["id"])
    assert result["status"] == "failed"
    assert "disk full" in (result["reason"] or "")
    assert not (spindle / "extra.txt").exists()
    assert (runtime / "marker.txt").read_text(encoding="utf-8") == "keep"
    assert validate_framework(root, expected_id="demo").valid


def test_gitignore_only_added_for_git_repository(client: TestClient, workspace: Path) -> None:
    _create_project(client)
    _propose_and_apply(client)
    root = workspace / "projects" / "demo"
    assert not (root / ".gitignore").exists()

    other_dir = workspace / "projects" / "git-project"
    other_dir.mkdir()
    (other_dir / ".git").mkdir()
    response = client.post(
        "/api/projects/attach",
        json={"path": str(other_dir), "id": "git-project"},
    )
    assert response.status_code == 200
    proposal = client.post("/api/projects/git-project/framework/propose").json()
    approved = client.post(f"/api/proposals/{proposal['id']}/approve", json={}).json()
    assert approved["status"] == "applied"
    assert ".spindle/runtime/" in (other_dir / ".gitignore").read_text(encoding="utf-8")


def test_directory_listing_returns_directories_only(client: TestClient, tmp_path: Path) -> None:
    base = tmp_path / "browse"
    base.mkdir()
    (base / "child").mkdir()
    (base / "file.txt").write_text("x", encoding="utf-8")
    response = client.get("/api/fs/directories", params={"path": str(base)})
    assert response.status_code == 200
    data = response.json()
    assert data["path"] == str(base.resolve())
    assert [item["name"] for item in data["directories"]] == ["child"]


def test_project_id_slug_and_conflict(client: TestClient) -> None:
    first = client.post("/api/projects", json={"name": "文档项目"}).json()
    assert first["id"].startswith("project-")
    duplicate = client.post("/api/projects", json={"name": "Demo", "id": "demo"})
    assert duplicate.status_code == 201
    conflict = client.post("/api/projects", json={"name": "Other", "id": "demo"})
    assert conflict.status_code == 400


def test_reject_proposal(client: TestClient) -> None:
    _create_project(client)
    proposal = client.post("/api/projects/demo/framework/propose").json()
    rejected = client.post(
        f"/api/proposals/{proposal['id']}/reject",
        json={"reason": "先不改"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    assert client.get("/api/projects/demo/framework").json()["status"] == "missing"


def test_slugify_ascii_only() -> None:
    assert slugify("Hello World") == "hello-world"
    assert slugify("文档项目") == ""
