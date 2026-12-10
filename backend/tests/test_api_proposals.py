"""提案 API 测试：走真实路由与临时工作区。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

PROJECT_YAML = """spindle_version: 1
id: {pid}
name: 产品说明
model: inherit
"""

ORGANIZATION_YAML = """version: 1
root: commander
roles:
  - id: commander
    reports_to: null
    title: 总指挥
"""

COMMANDER_ROLE = """id: commander
name: 总指挥
type: commander
boundaries:
  read: ["**"]
  write: [".spindle/roles/commander/MEMORY.md"]
"""


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(Settings(home=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.post("/api/projects", json={"name": "Demo", "id": "demo"})
        yield client


def _files(pid: str = "demo") -> list[dict]:
    return [
        {"path": ".spindle/project.yaml", "content": PROJECT_YAML.format(pid=pid)},
        {"path": ".spindle/organization.yaml", "content": ORGANIZATION_YAML},
        {"path": ".spindle/roles/commander/role.yaml", "content": COMMANDER_ROLE},
    ]


def _create(client: TestClient, **overrides) -> dict:
    body = {"type": "framework_create", "files": _files(), "reason": "项目需要组织"}
    body.update(overrides)
    response = client.post("/api/projects/demo/proposals", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_create_and_get_proposal(client: TestClient) -> None:
    proposal = _create(client)
    assert proposal["status"] == "pending"
    assert proposal["file_paths"][0] == ".spindle/project.yaml"
    assert "+id: demo" in proposal["diff"]

    fetched = client.get(f"/api/proposals/{proposal['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["files"][0]["content"].startswith("spindle_version: 1")


def test_list_proposals_by_status(client: TestClient) -> None:
    proposal = _create(client)
    pending = client.get("/api/projects/demo/proposals", params={"status": "pending"}).json()
    assert [p["id"] for p in pending["proposals"]] == [proposal["id"]]
    applied = client.get("/api/projects/demo/proposals", params={"status": "applied"}).json()
    assert applied["proposals"] == []


def test_list_rejects_unknown_project(client: TestClient) -> None:
    assert client.get("/api/projects/nope/proposals").status_code == 400


def test_approve_writes_framework(client: TestClient, tmp_path: Path) -> None:
    proposal = _create(client)
    approved = client.post(f"/api/proposals/{proposal['id']}/approve", json={"decided_by": "human"})
    assert approved.status_code == 200
    assert approved.json()["status"] == "applied"

    framework = client.get("/api/projects/demo/framework").json()
    assert framework["framework"] == "valid"
    saved = tmp_path / "workspace" / "projects" / "demo" / ".spindle" / "project.yaml"
    assert saved.is_file()


def test_approve_without_body_defaults_to_human(client: TestClient) -> None:
    proposal = _create(client)
    approved = client.post(f"/api/proposals/{proposal['id']}/approve")
    assert approved.json()["decided_by"] == "human"


def test_edit_then_approve_uses_edited_content(client: TestClient, tmp_path: Path) -> None:
    proposal = _create(client)
    files = _files()
    files[0]["content"] = PROJECT_YAML.format(pid="demo").replace("产品说明", "改过的名字")
    edited = client.patch(f"/api/proposals/{proposal['id']}", json={"files": files})
    assert edited.status_code == 200
    assert "改过的名字" in edited.json()["diff"]

    client.post(f"/api/proposals/{proposal['id']}/approve", json={"decided_by": "human"})
    saved = tmp_path / "workspace" / "projects" / "demo" / ".spindle" / "project.yaml"
    assert "改过的名字" in saved.read_text(encoding="utf-8")


def test_reject_keeps_disk_clean(client: TestClient, tmp_path: Path) -> None:
    proposal = _create(client)
    rejected = client.post(
        f"/api/proposals/{proposal['id']}/reject", json={"decided_by": "human", "reason": "重做"}
    )
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["error"] == "重做"
    assert not (tmp_path / "workspace" / "projects" / "demo" / ".spindle").exists()


def test_second_pending_proposal_allowed(client: TestClient) -> None:
    """多提案共存：同项目再建一份也成功，列表两条都能看到。"""
    first = _create(client)
    second = client.post(
        "/api/projects/demo/proposals",
        json={"type": "framework_create", "files": _files(), "reason": "再来一次"},
    )
    assert second.status_code == 201
    listing = client.get("/api/projects/demo/proposals").json()["proposals"]
    assert {first["id"], second.json()["id"]} <= {p["id"] for p in listing}


def test_invalid_type_returns_400(client: TestClient) -> None:
    response = client.post(
        "/api/projects/demo/proposals",
        json={"type": "nope", "files": _files(), "reason": "x"},
    )
    assert response.status_code == 400
    assert "未知提案类型" in response.json()["detail"]


def test_empty_files_rejected_by_schema(client: TestClient) -> None:
    response = client.post(
        "/api/projects/demo/proposals",
        json={"type": "framework_create", "files": [], "reason": "x"},
    )
    assert response.status_code == 422


def test_approve_unknown_proposal_returns_400(client: TestClient) -> None:
    response = client.post("/api/proposals/prop_nope/approve", json={"decided_by": "human"})
    assert response.status_code == 400
    assert "不存在" in response.json()["detail"]


def test_approve_broken_framework_reports_errors(client: TestClient) -> None:
    """只提交 project.yaml：落盘校验失败，状态 failed 并带原因。"""
    response = client.post(
        "/api/projects/demo/proposals",
        json={
            "type": "framework_create",
            "files": [{"path": ".spindle/project.yaml", "content": PROJECT_YAML.format(pid="demo")}],
            "reason": "不完整",
        },
    )
    proposal = response.json()
    approved = client.post(f"/api/proposals/{proposal['id']}/approve", json={"decided_by": "human"})
    assert approved.status_code == 200
    assert approved.json()["status"] == "failed"
    assert approved.json()["error"]


def test_cross_site_origin_still_blocked(client: TestClient) -> None:
    response = client.get(
        "/api/projects/demo/proposals", headers={"origin": "https://evil.example"}
    )
    assert response.status_code == 403
