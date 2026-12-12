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
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from app.api import task_runtime, tasks as tasks_api

    # 调度器注册表是进程级缓存：每个用例都换了 state.db，不清空会拿到上一个用例的库
    task_runtime.reset()
    # 取消任务会真的去起一轮对话；单测里没有模型，默认换成空实现，避免后台线程报错
    monkeypatch.setattr(tasks_api, "notify_task_cancelled", lambda *a, **k: None)
    app = create_app(Settings(home=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1") as test_client:
        yield test_client
    task_runtime.reset()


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


def test_cancel_task_notifies_dispatcher(client: TestClient, tmp_path: Path) -> None:
    """取消任务：状态变 cancelled，派单人进 payload，通知送到派单人会话。"""
    from app.api import tasks as tasks_api

    _project(client, tmp_path)
    store = TaskStore(tmp_path / "workspace" / "state.db")
    task = store.create(
        project_id="demo", title="写文档", acceptance_criteria="有 README",
        assignee_role_id="writer", dispatched_by="commander",
    )
    store.transition(project_id="demo", task_id=task.id, target=t.ASSIGNED, actor_type="commander")

    seen: list[tuple[str, str, str]] = []
    original = tasks_api.notify_task_cancelled

    def spy(project_id: str, *, task: t.Task, reason: str) -> str | None:
        seen.append((project_id, task.dispatched_by, reason))
        return None

    tasks_api.notify_task_cancelled = spy  # type: ignore[assignment]
    try:
        response = client.post(
            f"/api/projects/demo/tasks/{task.id}/cancel", params={"reason": "方向变了"}
        )
    finally:
        tasks_api.notify_task_cancelled = original

    assert response.status_code == 200
    assert response.json()["state"] == t.CANCELLED
    assert seen == [("demo", "commander", "方向变了")]
    detail = client.get(f"/api/projects/demo/tasks/{task.id}").json()["task"]
    assert detail["state"] == t.CANCELLED
    assert detail["dispatched_by"] == "commander"


def test_cancel_terminal_task_reports_error(client: TestClient, tmp_path: Path) -> None:
    """已取消的任务再取消要报错，不能静默成功。"""
    _project(client, tmp_path)
    store = TaskStore(tmp_path / "workspace" / "state.db")
    task = store.create(
        project_id="demo", title="写文档", acceptance_criteria="有 README", assignee_role_id="writer"
    )
    client.post(f"/api/projects/demo/tasks/{task.id}/cancel")
    again = client.post(f"/api/projects/demo/tasks/{task.id}/cancel")
    assert "error" in again.json()


def test_draft_supervision_reports_human_error_on_model_failure(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """模型超时/不可用时草案接口给人话错误，不能 500 裸异常把前端卡在生成中。"""
    from app.api import tasks as tasks_api

    _project(client, tmp_path)
    store = TaskStore(tmp_path / "workspace" / "state.db")
    task = store.create(
        project_id="demo", title="写文档", acceptance_criteria="有 README",
        assignee_role_id="writer", reviewer_role_id="commander",
    )
    for target in (t.ASSIGNED, t.RUNNING, t.SUBMITTED, t.REVIEWING, t.SUPERVISING):
        task = store.transition(
            project_id="demo", task_id=task.id, target=target, actor_type="system"
        )

    def explode(*a, **k):
        raise Exception("模型调用超时")  # httpx/openai 的异常不是 RuntimeError

    monkeypatch.setattr(tasks_api, "dispatcher_for", lambda *a, **k: object())
    monkeypatch.setattr(tasks_api, "supervision_for", lambda *a, **k: type(
        "S", (), {"draft": staticmethod(explode)}
    )())

    response = client.post(f"/api/projects/demo/tasks/{task.id}/supervision/draft")
    assert response.status_code == 200
    body = response.json()
    assert "error" in body
    assert "稍后重试" in body["error"]


def test_review_endpoints_work_on_cold_start(client: TestClient, tmp_path: Path) -> None:
    """服务重启后注册表为空，awaiting_human 的确认/驳回/详情仍应可用，不能 500。"""
    from app.api import task_runtime

    task_runtime.reset()  # 模拟冷启动：注册表清空
    _project(client, tmp_path)
    store = TaskStore(tmp_path / "workspace" / "state.db")
    task = store.create(
        project_id="demo", title="写文档", acceptance_criteria="有 README",
        assignee_role_id="writer", reviewer_role_id="commander",
    )
    for target in (t.ASSIGNED, t.RUNNING, t.SUBMITTED, t.REVIEWING, t.AWAITING_HUMAN):
        task = store.transition(project_id="demo", task_id=task.id, target=target, actor_type="system")

    detail = client.get(f"/api/projects/demo/tasks/{task.id}/review")
    assert detail.status_code == 200
    assert "detail" in detail.json()

    accepted = client.post(f"/api/projects/demo/tasks/{task.id}/accept")
    assert accepted.status_code == 200
    assert accepted.json()["state"] == t.ACCEPTED

