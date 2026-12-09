"""换 provider 未换 model 的针对性测试：必须明确报错，不静默沿用旧模型 id。"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.models import config as model_config
from app.models.config import ModelNotConfigured

SETTINGS = {
    "default": {"provider": "nvidia", "model": "stepfun-ai/step-5-preview"},
    "providers": {
        "nvidia": {
            "base_url": "https://integrate.api.nvidia.com/v1",
            "api_key": "${TEST_NVIDIA_KEY}",
            "models": ["stepfun-ai/step-5-preview"],
        },
        "local": {"base_url": "http://127.0.0.1:11434/v1", "api_key": "ollama"},
    },
}


@pytest.fixture()
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("TEST_NVIDIA_KEY", "secret-nvidia")
    home = tmp_path / "workspace"
    home.mkdir()
    (home / "settings.yaml").write_text(
        yaml.safe_dump(SETTINGS, allow_unicode=True), encoding="utf-8"
    )
    return home


def test_project_provider_only_raises(home: Path) -> None:
    """只换 provider 不换 model：项目层必须报错。"""
    with pytest.raises(ModelNotConfigured, match="模型 id"):
        model_config.resolve(home, project_model={"provider": "local"})


def test_role_provider_only_raises(home: Path) -> None:
    """只换 provider 不换 model：角色层也必须报错。"""
    with pytest.raises(ModelNotConfigured, match="模型 id"):
        model_config.resolve(home, role_model={"provider": "local"})


def test_project_provider_only_after_project_change_raises(home: Path) -> None:
    """项目层已换 provider，角色层再换 provider 仍缺 model：按角色层报错。"""
    with pytest.raises(ModelNotConfigured, match="role"):
        model_config.resolve(
            home,
            project_model={"provider": "nvidia", "model": "meta/llama-3.3-70b"},
            role_model={"provider": "local"},
        )


def test_model_only_keeps_provider(home: Path) -> None:
    """只换 model 沿用 provider：仍正常解析。"""
    resolved = model_config.resolve(home, project_model={"model": "meta/llama-3.3-70b"})
    assert resolved.provider == "nvidia"
    assert resolved.model == "meta/llama-3.3-70b"
    assert resolved.source == "project"


def test_provider_and_model_both_changed(home: Path) -> None:
    """provider 与 model 都换：仍正常解析。"""
    resolved = model_config.resolve(
        home, project_model={"provider": "local", "model": "qwen3"}
    )
    assert resolved.provider == "local"
    assert resolved.model == "qwen3"
    assert resolved.source == "project"
