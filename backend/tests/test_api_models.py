"""模型设置 API 测试：读写、密钥不外泄、未配置时的报错。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

SECRET = "sk-test-secret-123"


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("TEST_API_KEY", SECRET)
    home = tmp_path / "workspace"
    app = create_app(Settings(home=home))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client


def test_empty_settings_reports_no_providers(client: TestClient) -> None:
    body = client.get("/api/settings/models").json()
    assert body["providers"] == []
    assert body["default"]["provider"] == "nvidia"


def test_put_then_get(client: TestClient, tmp_path: Path) -> None:
    response = client.put(
        "/api/settings/models",
        json={
            "default": {"provider": "nvidia", "model": "stepfun-ai/step-5-preview"},
            "providers": {
                "nvidia": {
                    "base_url": "https://integrate.api.nvidia.com/v1",
                    "api_key": "${TEST_API_KEY}",
                    "models": ["stepfun-ai/step-5-preview"],
                }
            },
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["default"]["model"] == "stepfun-ai/step-5-preview"
    assert body["providers"][0]["has_key"] is True
    assert SECRET not in response.text

    saved = tmp_path / "workspace" / "settings.yaml"
    assert "${TEST_API_KEY}" in saved.read_text(encoding="utf-8")


def test_put_without_key_keeps_existing(client: TestClient, tmp_path: Path) -> None:
    client.put(
        "/api/settings/models",
        json={"providers": {"local": {"base_url": "http://127.0.0.1:11434/v1", "api_key": "ollama"}}},
    )
    client.put(
        "/api/settings/models",
        json={"providers": {"local": {"models": ["qwen3"]}}},
    )
    raw = yaml.safe_load((tmp_path / "workspace" / "settings.yaml").read_text(encoding="utf-8"))
    assert raw["providers"]["local"]["api_key"] == "ollama"
    assert raw["providers"]["local"]["models"] == ["qwen3"]


def test_test_endpoint_reports_not_configured(client: TestClient) -> None:
    body = client.post("/api/settings/models/test").json()
    assert body["ok"] is False
    assert "模型未配置" in body["error"]


def test_test_endpoint_never_returns_key(client: TestClient) -> None:
    """配置好但打不通时，错误里也不能出现密钥。"""
    client.put(
        "/api/settings/models",
        json={
            "default": {"provider": "nvidia", "model": "nope"},
            "providers": {
                "nvidia": {"base_url": "http://127.0.0.1:1/v1", "api_key": "${TEST_API_KEY}"}
            },
        },
    )
    body = client.post("/api/settings/models/test").json()
    assert body["ok"] is False
    assert SECRET not in str(body)


def test_project_model_view(client: TestClient, tmp_path: Path) -> None:
    client.post("/api/projects", json={"name": "Demo", "id": "demo"})
    client.put(
        "/api/settings/models",
        json={
            "default": {"provider": "nvidia", "model": "global-model"},
            "providers": {
                "nvidia": {"base_url": "https://x/v1", "api_key": "${TEST_API_KEY}"}
            },
        },
    )
    body = client.get("/api/projects/demo/model").json()
    assert body["model"] == "global-model"
    assert body["source"] == "global"
    assert SECRET not in str(body)


def test_project_model_override_is_used(client: TestClient, tmp_path: Path) -> None:
    client.post("/api/projects", json={"name": "Demo", "id": "demo"})
    client.put(
        "/api/settings/models",
        json={
            "default": {"provider": "nvidia", "model": "global-model"},
            "providers": {
                "nvidia": {"base_url": "https://x/v1", "api_key": "${TEST_API_KEY}"}
            },
        },
    )
    spindle = tmp_path / "workspace" / "projects" / "demo" / ".spindle"
    spindle.mkdir(parents=True)
    (spindle / "project.yaml").write_text(
        "spindle_version: 1\nid: demo\nname: x\nmodel: project-model\n", encoding="utf-8"
    )
    body = client.get("/api/projects/demo/model").json()
    assert body["model"] == "project-model"
    assert body["source"] == "project"


def test_project_model_missing_project(client: TestClient) -> None:
    assert client.get("/api/projects/nope/model").status_code == 400
