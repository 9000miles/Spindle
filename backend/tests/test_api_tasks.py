"""任务 API 测试：真实 HTTP 请求走一遍列表、详情、手动触发。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.domain import task as t
from app.main import create_app
from app.storage.tasks import TaskStore


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(Settings(home=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1") as test_client:
        yield test_client


def _project(client: TestClient, tmp_path: Path) -> str:
    response = client.post("/api/projects", json={"name": "demo", "id": "demo"})
    assert response.status_code == 201
    return "demo"


def test_task_list_and_detail(client: TestClient, tmp_path: Path) -> None:
    _project(client, tmp_path)
    store = TaskStore(tmp_path / "workspace" / "state.db")
    task = store.create(
        project_id="demo", title="写文档", acceptance_criteria="有 README", assignee_role_id="writer", dispatch_mode=t.DISPATCH_QUEUED
    )
    listed = client.get("/api/projects/demo/tasks").json()["tasks"]
    assert [item["id"] for item in listed] == [task.id]
    assert listed[0]["dispatch_mode"] == t.DISPATCH_QUEUED

    detail = client.get(f"/api/projects/demo/tasks/{task.id}").json()["task"]
    assert detail["title"] == "写文档"
    assert detail["acceptance_criteria"] == "有 README"


def test_task_detail_missing(client: TestClient, tmp_path: Path) -> None:
    _project(client, tmp_path)
    response = client.get("/api/projects/demo/tasks/task_nope")
    assert response.json()["error"] == "任务不存在"


def test_start_rejects_non_assigned(client: TestClient, tmp_path: Path) -> None:
    """created 状态的任务不能直接触发。"""
    _project(client, tmp_path)
    store = TaskStore(tmp_path / "workspace" / "state.db")
    task = store.create(
        project_id="demo", title="写文档", acceptance_criteria="有 README", assignee_role_id="writer"
    )
    response = client.post(f"/api/projects/demo/tasks/{task.id}/start")
    assert "error" in response.json()
