"""诊断测试：四层来源链、冲突项、密钥打码与只读端点。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from app.api.doctor import diagnose
from app.core.config import Settings
from app.domain.config import find_conflicts, resolve_layers
from app.main import create_app


def test_resolve_layers_local_wins_and_source_tracked() -> None:
    """同一键四层设不同值 → local 胜出，source 指向 local。"""
    layers = {
        "user": {"permission_mode": "acceptEdits"},
        "project": {"permission_mode": "plan"},
        "local": {"permission_mode": "bypass"},
    }
    effective = resolve_layers(layers)
    assert effective.values["permission_mode"] == "bypass"
    assert effective.source["permission_mode"] == "local"


def test_inherit_follows_upper_layer() -> None:
    """inherit 表示跟随上层，不覆盖已有值。"""
    effective = resolve_layers({"user": {"mode": "plan"}, "project": {"mode": "inherit"}})
    assert effective.values["mode"] == "plan"
    assert effective.source["mode"] == "user"


def test_managed_conflict_reported_and_not_overridden() -> None:
    """下层想覆盖 managed 红线 → 冲突被列出，生效值仍取 managed。"""
    managed = {"deny_tools": ["bash"]}
    layers = {"managed": managed, "user": {"deny_tools": ["curl"]}}
    assert find_conflicts(layers, managed)
    assert resolve_layers(layers, managed).values["deny_tools"] == ["bash"]


def test_diagnose_reports_sources_without_secret(tmp_path: Path) -> None:
    """体检输出含四层来源（user 全局 + project/local），且不带明文密钥。"""
    home = tmp_path / "workspace"
    home.mkdir()
    secret = "sk-should-not-leak"
    (home / "settings.yaml").write_text(
        yaml.safe_dump({"api_key": secret, "default": {"model": "m1"}}, allow_unicode=True),
        encoding="utf-8",
    )
    project = tmp_path / "proj"
    (project / ".spindle").mkdir(parents=True)
    (project / ".spindle" / "project.yaml").write_text("permission_mode: plan\n", encoding="utf-8")
    report = diagnose(Settings(home=home), project)
    assert {layer["name"] for layer in report["layers"]} == {
        "managed",
        "user",
        "project",
        "local",
    }
    assert report["effective"]["permission_mode"] == "plan"
    assert report["sources"]["permission_mode"] == "project"
    assert secret not in str(report)
    assert "api_key" not in report["effective"]
    assert report["secrets_redacted"]


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(Settings(home=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1") as test_client:
        yield test_client


def test_doctor_endpoint_exposes_report(client: TestClient) -> None:
    """GET /api/doctor 返回生效配置、来源链和冲突项。"""
    body = client.get("/api/doctor").json()
    assert "effective" in body and "sources" in body
    assert isinstance(body["conflicts"], list)
    assert len(body["layers"]) == 4


def test_effective_endpoint_echoes_scope(client: TestClient) -> None:
    """GET /api/config/effective 带 project/role 时原样回显查询范围。"""
    body = client.get("/api/config/effective?role=coder").json()
    assert body["role"] == "coder"
    assert "effective" in body
