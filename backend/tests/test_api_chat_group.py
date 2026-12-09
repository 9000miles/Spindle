"""群聊 API 冒烟：成员校验与会话隔离（不触发真实模型调用）。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.chat import _validate_members
from app.core.config import Settings
from app.domain.chat import KIND_USER, group_session_type
from app.main import create_app
from app.storage.chat import ChatStore


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(Settings(home=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client


def _register_with_framework(client: TestClient, tmp_path: Path) -> str:
    project = tmp_path / "proj"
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
    for role_id, role_type in (("lead", "commander"), ("dev", "executor")):
        (spindle / "roles" / role_id / "role.yaml").write_text(
            f"id: {role_id}\nname: {role_id}\ntype: {role_type}\nmission: 工作\n"
            f"boundaries:\n  write: [.spindle/roles/{role_id}/MEMORY.md]\n",
            encoding="utf-8",
        )
    created = client.post("/api/projects/attach", json={"path": str(project), "name": "Demo"})
    return created.json()["id"]


def test_group_chat_requires_members(client: TestClient, tmp_path: Path) -> None:
    pid = _register_with_framework(client, tmp_path)
    response = client.post(
        f"/api/projects/{pid}/chat",
        params={"session_type": "group:g1"},
        json={"content": "一起聊聊"},
    )
    assert response.status_code == 400


def test_group_chat_rejects_unknown_role(client: TestClient, tmp_path: Path) -> None:
    pid = _register_with_framework(client, tmp_path)
    response = client.post(
        f"/api/projects/{pid}/chat",
        params={"session_type": "group:g1"},
        json={"content": "一起聊聊", "members": ["not-a-role"]},
    )
    assert response.status_code == 400


def test_followup_group_message_reuses_stored_members(client: TestClient, tmp_path: Path) -> None:
    """已有群聊追发不带 members 时回退读首条消息的成员，不能报 400。"""
    pid = _register_with_framework(client, tmp_path)
    session_type = group_session_type("g1")
    store = ChatStore(tmp_path / "workspace" / "state.db")
    session = store.ensure_session(pid, session_type)
    store.add_message(
        session_id=session.id, kind=KIND_USER, content="首条", payload={"members": ["dev"]}
    )
    project_dir = tmp_path / "proj"
    # 追发不带 members：回退到首条消息存的成员，且无效角色被过滤。
    assert _validate_members(project_dir, session_type, None, store, session.id) == ["dev"]
    assert _validate_members(
        project_dir, session_type, ["dev"], store, session.id
    ) == ["dev"]
    # 完全没有成员（无 session）才报错。
    with pytest.raises(Exception):
        _validate_members(project_dir, session_type, None, store, None)


def test_group_messages_endpoint_is_isolated(client: TestClient, tmp_path: Path) -> None:
    pid = _register_with_framework(client, tmp_path)
    assert client.get(f"/api/projects/{pid}/messages", params={"session_type": "group:g1"}).status_code == 200
    assert client.get(f"/api/projects/{pid}/chat", params={"session_type": "group:g1"}).status_code == 200


def test_rename_group_session(client: TestClient, tmp_path: Path) -> None:
    pid = _register_with_framework(client, tmp_path)
    session_type = group_session_type("g1")
    ChatStore(tmp_path / "workspace" / "state.db").ensure_session(pid, session_type)
    response = client.put(
        f"/api/projects/{pid}/chat/name",
        params={"session_type": session_type},
        json={"name": "  开发 · 质检  "},
    )
    assert response.status_code == 200
    assert response.json()["name"] == "开发 · 质检"

    history = client.get(
        f"/api/projects/{pid}/messages", params={"session_type": session_type}
    ).json()
    assert history["session_name"] == "开发 · 质检"


def test_rename_rejects_commander(client: TestClient, tmp_path: Path) -> None:
    pid = _register_with_framework(client, tmp_path)
    response = client.put(
        f"/api/projects/{pid}/chat/name",
        json={"name": "随便"},
    )
    assert response.status_code == 400
