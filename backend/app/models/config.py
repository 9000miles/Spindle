"""模型配置：三级覆盖（角色 > 项目 > 全局）与密钥解析。

`workspace/settings.yaml` 是全局唯一真相源；项目与角色只能覆盖 provider/model，
base_url 与密钥始终来自全局，避免密钥散落到项目目录里。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

SETTINGS_FILE = "settings.yaml"
DEFAULT_PROVIDER = "nvidia"
DEFAULT_BASE_URL = "https://integrate.api.nvidia.com/v1"
INHERIT = "inherit"

_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class ModelNotConfigured(RuntimeError):
    """模型未配置或密钥缺失；必须明确报错，不回退到任何模板。"""


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    base_url: str
    api_key: str
    models: tuple[str, ...] = ()

    def has_key(self) -> bool:
        return bool(self.api_key.strip())


@dataclass(frozen=True)
class ResolvedModel:
    """一次模型调用的最终参数；source 说明它来自哪一层。"""

    provider: str
    base_url: str
    api_key: str
    model: str
    source: str
    # 思考档位由会话显式选择时才带；空表示不传，交给厂商默认
    effort: str | None = None

    def redacted(self) -> dict[str, Any]:
        """对外视图：密钥只报是否已配，绝不回传内容。"""
        return {
            "provider": self.provider,
            "model": self.model,
            "base_url": self.base_url,
            "source": self.source,
            "has_key": bool(self.api_key.strip()),
            "reasoning_effort": self.effort,
        }


def settings_path(home: Path) -> Path:
    return home / SETTINGS_FILE


def read_project_model_field(project_dir: Path) -> Any:
    """读 .spindle/project.yaml 的 model 字段；框架缺失或损坏时视为 inherit。

    刻意不抛框架错误：模型解析不该被组织树问题挡住。
    """
    meta = project_dir / ".spindle" / "project.yaml"
    if not meta.is_file():
        return None
    try:
        data = yaml.safe_load(meta.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return None
    return data.get("model") if isinstance(data, dict) else None


def load_raw(home: Path) -> dict[str, Any]:
    """读全局设置；文件不存在时返回空配置，不当作错误。"""
    path = settings_path(home)
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise ModelNotConfigured(f"{SETTINGS_FILE} 无法解析：{exc}") from exc
    if not isinstance(data, dict):
        raise ModelNotConfigured(f"{SETTINGS_FILE} 必须是映射结构")
    return data


def save_raw(home: Path, data: dict[str, Any]) -> None:
    """写全局设置；先写临时文件再替换，避免中断留下半个配置。"""
    home.mkdir(parents=True, exist_ok=True)
    path = settings_path(home)
    tmp = path.with_suffix(".yaml.tmp")
    tmp.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8", newline="\n"
    )
    os.replace(tmp, path)


def _expand(value: str) -> str:
    """把 ${VAR} 换成环境变量；缺失时留空，由调用方判定为未配置。"""
    return _ENV_PATTERN.sub(lambda m: os.environ.get(m.group(1), ""), value)


def _providers(raw: dict[str, Any]) -> dict[str, ProviderConfig]:
    section = raw.get("providers")
    providers: dict[str, ProviderConfig] = {}
    if not isinstance(section, dict):
        return providers
    for name, item in section.items():
        if not isinstance(item, dict):
            continue
        models = item.get("models") or []
        providers[str(name)] = ProviderConfig(
            name=str(name),
            base_url=_expand(str(item.get("base_url") or DEFAULT_BASE_URL)).rstrip("/"),
            api_key=_expand(str(item.get("api_key") or "")),
            models=tuple(str(m) for m in models) if isinstance(models, list) else (),
        )
    return providers


def _default_spec(raw: dict[str, Any]) -> tuple[str, str]:
    """全局默认 (provider, model)；缺省时给 NVIDIA NIM 的空模型，交给上层补。"""
    default = raw.get("default")
    if isinstance(default, dict):
        provider = str(default.get("provider") or DEFAULT_PROVIDER)
        model = str(default.get("model") or "")
        return provider, model
    return DEFAULT_PROVIDER, ""


def _provider_config(raw: dict[str, Any], provider: str) -> ProviderConfig:
    providers = _providers(raw)
    if provider in providers:
        return providers[provider]
    # 未登记的 provider 只给默认 base_url，密钥必然为空 → 明确报未配置
    return ProviderConfig(name=provider, base_url=DEFAULT_BASE_URL, api_key="")


def parse_override(value: Any, upper_provider: str) -> tuple[str, str | None] | None:
    """解析 project.yaml / role.yaml 的 model 字段。

    返回 None 表示 inherit（跟随上层），否则 (provider, model)。
    """
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text or text == INHERIT:
            return None
        # 只写模型 id 时沿用上层 provider，这是最常见的写法
        return upper_provider, text
    if isinstance(value, dict):
        provider = str(value.get("provider") or upper_provider)
        model = value.get("model")
        return provider, str(model) if model else None
    raise ModelNotConfigured(f"model 字段只能是 inherit、模型 id 或 {{provider, model}}，收到 {value!r}")


def _apply_override(
    provider: str, model: str, override: tuple[str, str | None], layer: str
) -> tuple[str, str]:
    """应用一层覆盖：换 provider 却没给模型时明确报错，不沿用旧厂商的模型 id。"""
    new_provider, model_id = override
    if new_provider != provider and model_id is None:
        raise ModelNotConfigured(
            f"{layer} 把 provider 换为 {new_provider}，但未指定该 provider 下的模型 id；"
            "请同时配置 provider 与 model"
        )
    return new_provider, model_id or model


def resolve(
    home: Path,
    project_model: Any = None,
    role_model: Any = None,
    session_model: Any = None,
    effort: str | None = None,
) -> ResolvedModel:
    """按角色 > 项目 > 全局解析出一次调用的最终参数。

    session_model 是人在对话页当场选的 provider/model，压过三级配置：人临时
    改这一轮用哪个模型，比静态配置更该生效。effort 只由会话显式选择时传入。
    """
    raw = load_raw(home)
    provider, model = _default_spec(raw)
    source = "global"

    project_override = parse_override(project_model, provider)
    if project_override is not None:
        provider, model = _apply_override(provider, model, project_override, "project")
        source = "project"

    role_override = parse_override(role_model, provider)
    if role_override is not None:
        provider, model = _apply_override(provider, model, role_override, "role")
        source = "role"

    session_override = parse_override(session_model, provider)
    if session_override is not None:
        provider, model = _apply_override(provider, model, session_override, "session")
        source = "session"

    config = _provider_config(raw, provider)
    if not model:
        raise ModelNotConfigured(
            f"模型未配置：请在设置里指定 provider 与模型 id（当前 provider={provider}）"
        )
    if not config.has_key():
        raise ModelNotConfigured(
            f"provider {provider} 缺少 api_key：请在 {settings_path(home)} 里配置，"
            f"或设置环境变量后写 ${{VAR}} 引用"
        )
    return ResolvedModel(
        provider=provider,
        base_url=config.base_url,
        api_key=config.api_key,
        model=model,
        source=source,
        effort=effort or None,
    )


def describe(home: Path) -> dict[str, Any]:
    """设置页用视图：provider 列表、默认模型、密钥是否已配。"""
    raw = load_raw(home)
    provider, model = _default_spec(raw)
    providers = _providers(raw)
    return {
        "default": {"provider": provider, "model": model},
        "providers": [
            {
                "name": item.name,
                "base_url": item.base_url,
                "has_key": item.has_key(),
                "models": list(item.models),
            }
            for item in providers.values()
        ],
    }
