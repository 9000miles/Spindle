"""对话 API 会话隔离冒烟：session_type 作为 query 参数不被依赖注入冲突破坏。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.chat import event_visible
from app.core.config import Settings
from app.main import create_app
from app.orchestrator.chat import ChatService


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(Settings(home=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client


def test_messages_and_current_run_accept_session_type(client: TestClient) -> None:
    client.post("/api/projects", json={"name": "demo"})
    # 默认会话与角色会话的查询参数都要能被端点与依赖同时正确解析
    assert client.get("/api/projects/demo/messages").status_code == 200
    assert client.get("/api/projects/demo/messages", params={"session_type": "role:dev"}).status_code == 200
    assert client.get("/api/projects/demo/chat").status_code == 200
    assert client.get("/api/projects/demo/chat", params={"session_type": "role:dev"}).status_code == 200


def test_send_message_returns_session_id(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """发消息返回体必须带 session_id；回归 chat.py 曾误用未定义的 session.id。"""
    client.post("/api/projects", json={"name": "demo"})

    # 后台运行替换为空实现，并主动收尾运行态，避免污染模块级 _active。
    def fake_run(self, session_id, run_id, user_message) -> None:
        self._on_done(run_id)

    monkeypatch.setattr(ChatService, "_run", fake_run)

    response = client.post("/api/projects/demo/chat", json={"content": "你好"})
    assert response.status_code == 202
    body = response.json()
    assert body["session_id"]
    assert body["message"]["content"] == "你好"


def test_event_visible_filters_by_session() -> None:
    """会话隔离核心规则：只放行本会话与无归属事件，别会话正文挡掉。"""
    mine = {"session_id": "sess_a"}
    theirs = {"session_id": "sess_b"}
    system = {"session_id": None}
    assert event_visible(mine, "sess_a")
    assert not event_visible(theirs, "sess_a")
    assert event_visible(system, "sess_a")  # 无归属系统事件（如编排同步）放行
    # 冷启动：会话尚未建立时只放行无归属事件，别会话正文不能漏进来。
    assert not event_visible(mine, None)
    assert not event_visible(theirs, None)
    assert event_visible(system, None)


def test_project_list_has_card_aggregates(client: TestClient) -> None:
    client.post("/api/projects", json={"name": "demo"})
    project = client.get("/api/projects").json()["projects"][0]
    assert project["role_count"] == 0  # 框架尚未建立
    assert project["task_count"] == 0
    assert project["last_activity"] is None


def test_conversations_endpoint_lists_per_session_summaries(client: TestClient) -> None:
    """对话块接口：项目存在即 200，返回 conversations 列表。"""
    client.post("/api/projects", json={"name": "demo"})
    response = client.get("/api/projects/demo/conversations")
    assert response.status_code == 200
    assert response.json() == {"conversations": []}
