"""组织与角色只读接口测试：前端组织页的唯一数据来源。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(Settings(home=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client


def _register(client: TestClient, tmp_path: Path, framework: bool = True) -> tuple[Path, str]:
    """接入项目并返回 (目录, 实际项目 id)；id 由名称推导，不能写死。"""
    project = tmp_path / "proj"
    project.mkdir()
    created = client.post("/api/projects/attach", json={"path": str(project), "name": "Demo"})
    project_id = created.json()["id"]
    if framework:
        _write_framework(project)
    return project, project_id


def _write_framework(project: Path) -> None:
    spindle = project / ".spindle"
    (spindle / "roles" / "lead").mkdir(parents=True)
    (spindle / "roles" / "dev").mkdir()
    (spindle / "project.yaml").write_text(
        "spindle_version: 1\nid: proj\nname: Demo\n", encoding="utf-8"
    )
    (spindle / "organization.yaml").write_text(
        "version: 1\nroot: lead\nroles:\n"
        "  - id: lead\n    reports_to: null\n    title: 总指挥\n"
        "  - id: dev\n    reports_to: lead\n    title: 开发\n",
        encoding="utf-8",
    )
    (spindle / "roles" / "lead" / "role.yaml").write_text(
        "id: lead\nname: 总指挥\ntype: commander\nmission: 统筹\n"
        "boundaries:\n  write: [.spindle/roles/lead/MEMORY.md]\n",
        encoding="utf-8",
    )
    (spindle / "roles" / "dev" / "role.yaml").write_text(
        "id: dev\nname: 开发\ntype: executor\nmission: 写代码\n"
        "boundaries:\n  write: [.spindle/roles/dev/MEMORY.md]\n",
        encoding="utf-8",
    )


def test_organization_returns_tree(client: TestClient, tmp_path: Path) -> None:
    _, pid = _register(client, tmp_path)
    body = client.get(f"/api/projects/{pid}/organization").json()

    assert body["status"] == "valid"
    assert body["root"] == "lead"
    by_id = {r["id"]: r for r in body["roles"]}
    assert by_id["lead"]["subordinates"] == ["dev"]
    assert by_id["dev"]["reports_to"] == "lead"
    assert by_id["dev"]["mission"] == "写代码"


def test_organization_empty_when_framework_missing(
    client: TestClient, tmp_path: Path
) -> None:
    _, pid = _register(client, tmp_path, framework=False)
    body = client.get(f"/api/projects/{pid}/organization").json()

    assert body["status"] == "missing"
    assert body["roles"] == []
    assert body["root"] is None


def test_organization_reports_invalid_errors(client: TestClient, tmp_path: Path) -> None:
    project, pid = _register(client, tmp_path, framework=False)
    spindle = project / ".spindle"
    spindle.mkdir()
    (spindle / "project.yaml").write_text("spindle_version: 1\n", encoding="utf-8")

    body = client.get(f"/api/projects/{pid}/organization").json()
    assert body["status"] == "invalid"
    assert any("organization" in e for e in body["errors"])


def test_role_detail_includes_relations_and_memory(
    client: TestClient, tmp_path: Path
) -> None:
    project, pid = _register(client, tmp_path)
    (project / ".spindle" / "roles" / "dev" / "MEMORY.md").write_text(
        "- 记住先写测试\n", encoding="utf-8"
    )

    body = client.get(f"/api/projects/{pid}/roles/dev").json()
    assert body["id"] == "dev"
    assert body["title"] == "开发"
    assert body["reports_to"] == "lead"
    assert body["subordinates"] == []
    assert body["memory"] == "- 记住先写测试\n"
    assert body["definition"]["type"] == "executor"


def test_role_detail_missing_memory_is_empty(client: TestClient, tmp_path: Path) -> None:
    _, pid = _register(client, tmp_path)
    body = client.get(f"/api/projects/{pid}/roles/lead").json()
    assert body["memory"] == ""


def test_unknown_role_is_reported(client: TestClient, tmp_path: Path) -> None:
    _, pid = _register(client, tmp_path)
    body = client.get(f"/api/projects/{pid}/roles/ghost").json()
    assert body["status"] == "missing"
    assert "ghost" in body["errors"][0]
