"""模型设置路由：全局配置读写与试连。

密钥只写不读：接口回传 has_key，永不回传明文。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import get_projects, get_settings
from app.core.config import Settings
from app.domain.project_service import ProjectService
from app.models import config as model_config
from app.models.client import ping

router = APIRouter(tags=["models"])


class DefaultBody(BaseModel):
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)


class ProviderBody(BaseModel):
    base_url: str | None = None
    api_key: str | None = None
    models: list[str] | None = None


class UpdateModelsBody(BaseModel):
    default: DefaultBody | None = None
    providers: dict[str, ProviderBody] | None = None


def _apply_update(raw: dict[str, Any], body: UpdateModelsBody) -> dict[str, Any]:
    """合并写入，只动请求里出现的字段；密钥留空表示不修改。"""
    updated = dict(raw)

    if body.providers is not None:
        providers = dict(updated.get("providers") or {})
        for name, patch in body.providers.items():
            current = dict(providers.get(name) or {})
            if patch.base_url is not None:
                current["base_url"] = patch.base_url
            if patch.api_key:
                current["api_key"] = patch.api_key
            if patch.models is not None:
                current["models"] = list(patch.models)
            providers[name] = current
        updated["providers"] = providers

    if body.default is not None:
        updated["default"] = {"provider": body.default.provider, "model": body.default.model}

    return updated


@router.get("/api/settings/models")
def get_models(settings: Settings = Depends(get_settings)) -> dict:
    return model_config.describe(settings.home)


@router.put("/api/settings/models")
def put_models(
    body: UpdateModelsBody, settings: Settings = Depends(get_settings)
) -> dict:
    raw = model_config.load_raw(settings.home)
    model_config.save_raw(settings.home, _apply_update(raw, body))
    return model_config.describe(settings.home)


@router.post("/api/settings/models/test")
def test_models(settings: Settings = Depends(get_settings)) -> dict:
    """按全局配置试连；未配置时返回 ok=false 与原因，不抛 500。"""
    try:
        resolved = model_config.resolve(settings.home)
    except model_config.ModelNotConfigured as exc:
        return {"ok": False, "error": str(exc)}
    return ping(resolved)


@router.post("/api/projects/{project_id}/model/test")
def test_project_model(
    project_id: str,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """按三级配置解析后试连，返回生效来源（global / project / role）。"""
    project_dir = projects.resolve_dir(project_id)
    project_model = model_config.read_project_model_field(project_dir)
    try:
        resolved = model_config.resolve(settings.home, project_model=project_model)
    except model_config.ModelNotConfigured as exc:
        return {"ok": False, "error": str(exc)}
    return ping(resolved)


@router.get("/api/projects/{project_id}/model")
def get_project_model(
    project_id: str,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """展示该项目当前生效的模型，密钥只报是否已配。"""
    project_dir = projects.resolve_dir(project_id)
    project_model = model_config.read_project_model_field(project_dir)
    try:
        return model_config.resolve(settings.home, project_model=project_model).redacted()
    except model_config.ModelNotConfigured as exc:
        return {"configured": False, "error": str(exc)}


__all__ = ["router"]
