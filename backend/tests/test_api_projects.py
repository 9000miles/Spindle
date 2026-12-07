"""API 层测试：用临时工作区跑真实请求。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    # 配置由 create_app 注入，中间件、生命周期与路由拿到的是同一个临时工作区
    app = create_app(Settings(home=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client


def test_health_creates_workspace(client: TestClient, tmp_path: Path) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert (tmp_path / "workspace" / "state.db").is_file()


def test_create_and_list_project(client: TestClient) -> None:
    created = client.post("/api/projects", json={"name": "Product Doc"})
    assert created.status_code == 201
    project = created.json()
    assert project["id"] == "product-doc"
    assert project["framework"] == "missing"

    listed = client.get("/api/projects").json()["projects"]
    assert [p["id"] for p in listed] == ["product-doc"]
    assert listed[0]["available"] is True


def test_create_project_with_explicit_id(client: TestClient) -> None:
    created = client.post("/api/projects", json={"name": "任意名", "id": "demo"})
    assert created.status_code == 201
    assert created.json()["id"] == "demo"


def test_create_project_rejects_bad_id(client: TestClient) -> None:
    response = client.post("/api/projects", json={"name": "x", "id": "Bad Id"})
    assert response.status_code == 400
    assert "项目 ID" in response.json()["detail"]


def test_duplicate_id_rejected(client: TestClient) -> None:
    client.post("/api/projects", json={"name": "demo"})
    response = client.post("/api/projects", json={"name": "other", "id": "demo"})
    assert response.status_code == 400


def test_attach_existing_directory(client: TestClient, tmp_path: Path) -> None:
    target = tmp_path / "existing"
    target.mkdir()
    response = client.post("/api/projects/attach", json={"path": str(target)})
    assert response.status_code == 201
    body = response.json()
    assert body["managed"] is False
    assert body["path"] == str(target.resolve())

    # 同一路径再次接入复用原记录，不重复登记
    again = client.post("/api/projects/attach", json={"path": str(target)})
    assert again.json()["id"] == body["id"]
    assert len(client.get("/api/projects").json()["projects"]) == 1


def test_attach_missing_directory(client: TestClient, tmp_path: Path) -> None:
    response = client.post(
        "/api/projects/attach", json={"path": str(tmp_path / "nope")}
    )
    assert response.status_code == 400
    assert "不存在" in response.json()["detail"]


def test_framework_endpoint(client: TestClient) -> None:
    client.post("/api/projects", json={"name": "demo"})
    body = client.get("/api/projects/demo/framework").json()
    assert body == {"project_id": "demo", "framework": "missing"}


def test_unknown_project_returns_400(client: TestClient) -> None:
    assert client.get("/api/projects/nope").status_code == 400
    assert client.get("/api/projects/nope/framework").status_code == 400


def test_foreign_origin_rejected(client: TestClient) -> None:
    response = client.get("/api/projects", headers={"origin": "http://evil.com"})
    assert response.status_code == 403


def test_local_origin_accepted(client: TestClient) -> None:
    response = client.get("/api/projects", headers={"origin": "http://127.0.0.1:5173"})
    assert response.status_code == 200
