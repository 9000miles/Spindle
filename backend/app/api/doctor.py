"""只读诊断：显示系统实际用了哪些设置、有没有互相打架。

设计依据见 `Docs/设计/M3产品规划/06-扩展与可观测集成.md` §5「分层配置 + 诊断」：
分层解析放领域核心 `domain/config.py`，这里只负责读文件、调解析、输出只读视图；
密钥按约定打码，绝不回传明文内容。
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, Depends, Query

from app.api.deps import get_settings
from app.core.config import Settings
from app.domain.config import find_conflicts, is_secret_key, resolve_layers
from app.models.config import load_raw, settings_path

router = APIRouter(prefix="/api", tags=["doctor"])


def _read_mapping(path: Path) -> dict[str, Any]:
    """读一层 YAML 配置；文件缺失或结构不对就当空，不让诊断被坏文件挡住。"""
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def _layer_sources(
    settings: Settings, project_dir: Path | None
) -> Iterator[tuple[str, Path, dict[str, Any]]]:
    """按 managed < user < project < local 的顺序给出每层内容与来源文件。"""
    meta = project_dir / ".spindle" if project_dir is not None else Path(".spindle")
    yield "managed", Path("spindle/managed.yaml"), {}  # 框架随发布；当前未启用，仅占来源位
    yield "user", settings_path(settings.home), load_raw(settings.home)
    yield "project", meta / "project.yaml", _read_mapping(meta / "project.yaml")
    yield "local", meta / "local.yaml", _read_mapping(meta / "local.yaml")


def _collect(settings: Settings, project_dir: Path | None) -> dict[str, Any]:
    """把四层读进来，算出生效值与来源链、冲突项。"""
    sources = list(_layer_sources(settings, project_dir))
    layers = {name: data for name, _, data in sources}
    managed = layers["managed"]
    effective = resolve_layers(layers, managed)
    conflicts = find_conflicts(layers, managed)
    return {
        "layers": [
            {
                "name": name,
                "source": str(path),
                "keys": sorted(k for k in data if not is_secret_key(str(k))),
            }
            for name, path, data in sources
        ],
        "effective": effective.values,
        "sources": effective.source,
        "conflicts": conflicts,
    }


def diagnose(settings: Settings, project_dir: Path | None = None) -> dict[str, Any]:
    """体检报告：生效配置 + 来源链 + 冲突项 + 密钥打码状态。"""
    report = _collect(settings, project_dir)
    raw_user = load_raw(settings.home)
    return {
        **report,
        "settings_file": str(settings_path(settings.home)),
        "secrets_redacted": True,
        "has_secret_configured": any(is_secret_key(str(k)) for k in raw_user),
    }


@router.get("/doctor")
def doctor(
    settings: Settings = Depends(get_settings),
    project: str | None = Query(default=None, description="项目根目录；不传只看全局"),
) -> dict[str, Any]:
    """只读体检：当前生效设置、四层来源、冲突项；不返回任何明文密钥。"""
    return diagnose(settings, Path(project).expanduser() if project else None)


@router.get("/config/effective")
def config_effective(
    settings: Settings = Depends(get_settings),
    project: str | None = Query(default=None, description="项目根目录"),
    role: str | None = Query(default=None, description="角色 id；当前配置层未细分到角色"),
) -> dict[str, Any]:
    """解析后的有效配置 + 每层来源；role 参数预留，当前角色层来自 project.yaml。"""
    report = _collect(settings, Path(project).expanduser() if project else None)
    return {**report, "role": role}


__all__ = ["router", "diagnose"]
