"""模型三级配置测试：继承、覆盖、密钥解析与报错。"""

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


def test_global_default(home: Path) -> None:
    resolved = model_config.resolve(home)
    assert resolved.provider == "nvidia"
    assert resolved.model == "stepfun-ai/step-5-preview"
    assert resolved.source == "global"
    assert resolved.api_key == "secret-nvidia"


def test_project_override_by_model_id(home: Path) -> None:
    """只写模型 id 时沿用全局 provider。"""
    resolved = model_config.resolve(home, project_model="meta/llama-3.3-70b")
    assert resolved.provider == "nvidia"
    assert resolved.model == "meta/llama-3.3-70b"
    assert resolved.source == "project"


def test_project_override_by_object(home: Path) -> None:
    resolved = model_config.resolve(home, project_model={"provider": "local", "model": "qwen3"})
    assert resolved.provider == "local"
    assert resolved.base_url == "http://127.0.0.1:11434/v1"
    assert resolved.source == "project"


def test_role_beats_project(home: Path) -> None:
    resolved = model_config.resolve(
        home,
        project_model="meta/llama-3.3-70b",
        role_model={"provider": "local", "model": "qwen3"},
    )
    assert resolved.provider == "local"
    assert resolved.model == "qwen3"
    assert resolved.source == "role"


def test_inherit_falls_back(home: Path) -> None:
    resolved = model_config.resolve(home, project_model="inherit", role_model=None)
    assert resolved.source == "global"
    assert resolved.model == "stepfun-ai/step-5-preview"


def test_role_inherit_keeps_project(home: Path) -> None:
    resolved = model_config.resolve(
        home, project_model="meta/llama-3.3-70b", role_model="inherit"
    )
    assert resolved.source == "project"
    assert resolved.model == "meta/llama-3.3-70b"


def test_missing_key_raises(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEST_NVIDIA_KEY")
    with pytest.raises(ModelNotConfigured, match="api_key"):
        model_config.resolve(home)


def test_missing_model_raises(tmp_path: Path) -> None:
    home = tmp_path / "empty"
    home.mkdir()
    with pytest.raises(ModelNotConfigured, match="模型未配置"):
        model_config.resolve(home)


def test_unknown_provider_has_no_key(home: Path) -> None:
    with pytest.raises(ModelNotConfigured, match="api_key"):
        model_config.resolve(home, project_model={"provider": "nope", "model": "x"})


def test_redacted_hides_key(home: Path) -> None:
    view = model_config.resolve(home).redacted()
    assert "secret-nvidia" not in str(view)
    assert view["has_key"] is True


def test_describe_never_leaks_key(home: Path) -> None:
    data = model_config.describe(home)
    assert "secret-nvidia" not in str(data)
    assert {p["name"] for p in data["providers"]} == {"nvidia", "local"}
    assert data["default"]["model"] == "stepfun-ai/step-5-preview"


def test_save_roundtrip(home: Path) -> None:
    raw = model_config.load_raw(home)
    raw["default"] = {"provider": "local", "model": "qwen3"}
    model_config.save_raw(home, raw)
    assert model_config.load_raw(home)["default"]["model"] == "qwen3"


def test_bad_model_field_raises(home: Path) -> None:
    with pytest.raises(ModelNotConfigured, match="model 字段"):
        model_config.resolve(home, project_model=["weird"])


def test_missing_settings_file_is_not_fatal(tmp_path: Path) -> None:
    home = tmp_path / "empty"
    home.mkdir()
    assert model_config.describe(home)["providers"] == []
