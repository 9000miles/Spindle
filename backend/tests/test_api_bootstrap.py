"""bootstrap 编排与接口测试：用假模型验证提案真的落库。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.client import ChatReply
from app.runtime import loop


def _tool_reply(call_id: str, name: str, arguments: str) -> ChatReply:
    return ChatReply(
        text="",
        tool_calls=({"id": call_id, "name": name, "arguments": arguments},),
    )


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(Settings(home=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client


def _configure_models(client: TestClient) -> None:
    client.put(
        "/api/settings/models",
        json={
            "default": {"provider": "nvidia", "model": "fake-model"},
            "providers": {
                "nvidia": {"base_url": "https://x/v1", "api_key": "fake-key", "models": ["fake-model"]}
            },
        },
    )


def test_propose_without_model_config_fails_clearly(client: TestClient) -> None:
    client.post("/api/projects", json={"name": "Demo", "id": "demo"})
    response = client.post("/api/projects/demo/framework/propose")
    assert response.status_code == 400
    assert response.json()["code"] == "model_not_configured"
    assert "模型未配置" in response.json()["detail"]


def test_propose_creates_pending_proposal(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """模型提出提案后，提案应入库并出现在列表里。"""
    client.post("/api/projects", json={"name": "Demo", "id": "demo"})
    _configure_models(client)

    files = (
        '[{"path":".spindle/project.yaml","content":"spindle_version: 1\\nid: demo\\nname: Demo\\n"},'
        '{"path":".spindle/organization.yaml","content":"version: 1\\nroot: commander\\nroles:\\n'
        '  - id: commander\\n    reports_to: null\\n    title: 总指挥\\n"},'
        '{"path":".spindle/roles/commander/role.yaml","content":"id: commander\\nname: 总指挥\\n'
        'type: commander\\nboundaries:\\n  write: [.spindle/roles/commander/MEMORY.md]\\n"}]'
    )
    replies = [
        _tool_reply("c1", "scan_project", "{}"),
        _tool_reply(
            "c2",
            "propose_change",
            '{"type":"framework_create","reason":"单角色足够","files":' + files + "}",
        ),
    ]

    def fake_chat(model, messages, *, tools=None, temperature=0.2):  # noqa: ANN001
        return replies.pop(0)

    monkeypatch.setattr(loop, "chat", fake_chat)

    response = client.post("/api/projects/demo/framework/propose")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["proposal_id"]

    listed = client.get("/api/projects/demo/proposals").json()["proposals"]
    assert [p["id"] for p in listed] == [body["proposal_id"]]
    assert listed[0]["status"] == "pending"
    assert listed[0]["reason"] == "单角色足够"

    approved = client.post(
        f"/api/proposals/{body['proposal_id']}/approve", json={"decided_by": "human"}
    )
    assert approved.json()["status"] == "applied"
    assert client.get("/api/projects/demo/framework").json()["framework"] == "valid"


def test_propose_refused_when_framework_valid(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.post("/api/projects", json={"name": "Demo", "id": "demo"})
    _configure_models(client)
    spindle = tmp_path / "workspace" / "projects" / "demo" / ".spindle"
    (spindle / "roles" / "commander").mkdir(parents=True)
    (spindle / "project.yaml").write_text(
        "spindle_version: 1\nid: demo\nname: Demo\n", encoding="utf-8"
    )
    (spindle / "organization.yaml").write_text(
        "version: 1\nroot: commander\nroles:\n  - id: commander\n    reports_to: null\n    title: 总指挥\n",
        encoding="utf-8",
    )
    (spindle / "roles" / "commander" / "role.yaml").write_text(
        "id: commander\nname: 总指挥\ntype: commander\nboundaries:\n"
        "  write: [.spindle/roles/commander/MEMORY.md]\n",
        encoding="utf-8",
    )

    response = client.post("/api/projects/demo/framework/propose")
    assert response.status_code == 400
    assert "不需要 bootstrap" in response.json()["detail"]
