"""会话级模型与思考档位接口：读写、校验与探测缓存。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models import effort as effort_probe
from app.models.config import ResolvedModel
from app.orchestrator.chat import ChatService

SETTINGS = {
    "default": {"provider": "bigmodel", "model": "glm-5.3-flash"},
    "providers": {
        "bigmodel": {
            "base_url": "https://open.bigmodel.cn/api/paas/v4",
            "api_key": "test-key",
            "models": ["glm-5.3-flash", "glm-4.6"],
        },
        "nvidia": {
            "base_url": "https://integrate.api.nvidia.com/v1",
            "api_key": "test-key",
            "models": ["stepfun-ai/step-5-preview"],
        },
    },
}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    home = tmp_path / "workspace"
    home.mkdir()
    (home / "settings.yaml").write_text(
        yaml.safe_dump(SETTINGS, allow_unicode=True), encoding="utf-8"
    )
    # 后台运行替换为空实现，避免真去调模型；只测设置读写与探测接线。
    monkeypatch.setattr(
        ChatService, "_run", lambda self, session_id, run_id, user_message: self._on_done(run_id)
    )
    app = create_app(Settings(home=home))
    with TestClient(app, base_url="http://127.0.0.1") as test_client:
        test_client.post("/api/projects", json={"name": "demo"})
        test_client.post("/api/projects/demo/chat", json={"content": "你好"})
        yield test_client


def test_settings_default_follows_global(client: TestClient) -> None:
    body = client.get("/api/projects/demo/chat/settings").json()
    assert body["model"]["provider"] == "bigmodel"
    assert body["model"]["model"] == "glm-5.3-flash"
    assert body["model"]["source"] == "global"
    assert body["override"] is None
    assert body["reasoning_effort"] is None
    assert {(item["provider"], item["model"]) for item in body["models"]} == {
        ("bigmodel", "glm-5.3-flash"),
        ("bigmodel", "glm-4.6"),
        ("nvidia", "stepfun-ai/step-5-preview"),
    }


def test_patch_sets_session_override(client: TestClient) -> None:
    response = client.patch(
        "/api/projects/demo/chat/settings",
        json={"provider": "nvidia", "model": "stepfun-ai/step-5-preview", "reasoning_effort": "low"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["override"] == {"provider": "nvidia", "model": "stepfun-ai/step-5-preview"}
    assert body["model"]["source"] == "session"
    assert body["reasoning_effort"] == "low"
    # 再读一次仍是会话级设置，不会退回全局默认
    again = client.get("/api/projects/demo/chat/settings").json()
    assert again["model"]["model"] == "stepfun-ai/step-5-preview"
    assert again["reasoning_effort"] == "low"


def test_patch_clears_override(client: TestClient) -> None:
    client.patch(
        "/api/projects/demo/chat/settings",
        json={"provider": "nvidia", "model": "stepfun-ai/step-5-preview"},
    )
    body = client.patch(
        "/api/projects/demo/chat/settings",
        json={"provider": None, "model": None, "reasoning_effort": None},
    ).json()
    assert body["override"] is None
    assert body["model"]["source"] == "global"
    assert body["reasoning_effort"] is None


def test_patch_partial_keeps_other_fields(client: TestClient) -> None:
    """只改档位时模型保持不变；只改模型时档位保持不变。"""
    client.patch(
        "/api/projects/demo/chat/settings",
        json={"provider": "nvidia", "model": "stepfun-ai/step-5-preview"},
    )
    body = client.patch(
        "/api/projects/demo/chat/settings", json={"reasoning_effort": "high"}
    ).json()
    assert body["model"]["model"] == "stepfun-ai/step-5-preview"
    assert body["reasoning_effort"] == "high"


def test_patch_rejects_unknown_model(client: TestClient) -> None:
    response = client.patch(
        "/api/projects/demo/chat/settings", json={"provider": "bigmodel", "model": "not-exist"}
    )
    assert response.status_code == 400
    assert "不在工作区配置里" in response.text


def test_patch_rejects_half_pair(client: TestClient) -> None:
    response = client.patch(
        "/api/projects/demo/chat/settings", json={"provider": "nvidia"}
    )
    assert response.status_code == 400
    assert "同时" in response.text


def test_patch_rejects_unknown_effort(client: TestClient) -> None:
    response = client.patch(
        "/api/projects/demo/chat/settings", json={"reasoning_effort": "turbo"}
    )
    assert response.status_code == 400
    assert "思考档位" in response.text


def test_patch_without_session_fails(client: TestClient) -> None:
    """还没发过消息的会话没有记录，改设置要明确报错而不是静默丢弃。"""
    response = client.patch(
        "/api/projects/demo/chat/settings?session_type=role:ghost", json={"reasoning_effort": "low"}
    )
    assert response.status_code == 400
    assert "先发一条消息" in response.text


def test_efforts_uses_cache(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """首次探测落库，第二次直接读缓存；探测只该发生一次。"""
    calls: list[ResolvedModel] = []

    def fake_probe(model: ResolvedModel) -> list[str]:
        calls.append(model)
        return ["low", "high"]

    monkeypatch.setattr(effort_probe, "probe", fake_probe)
    first = client.get("/api/projects/demo/chat/settings/efforts").json()
    assert first["efforts"] == ["low", "high"]
    assert first["cached"] is False
    second = client.get("/api/projects/demo/chat/settings/efforts").json()
    assert second["efforts"] == ["low", "high"]
    assert second["cached"] is True
    assert len(calls) == 1


def test_efforts_reports_probe_failure(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """探测没跑成要说清原因，不能假装「不支持档位」。"""

    def boom(model: ResolvedModel) -> list[str]:
        raise effort_probe.EffortProbeFailed("限流了")

    monkeypatch.setattr(effort_probe, "probe", boom)
    response = client.get("/api/projects/demo/chat/settings/efforts")
    assert response.status_code == 400
    assert "限流了" in response.text
