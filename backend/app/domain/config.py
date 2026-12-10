"""分层配置解析：managed < user < project < local，纯领域逻辑。

设计依据见 `Docs/设计/M3产品规划/06-扩展与可观测集成.md` §5。这里只做
确定性合并与冲突检测，不读环境变量、不碰模型、不依赖 Web 框架。配置的
实际读取由 API 层完成并喂进来，方便单测。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

INHERIT = "inherit"
LAYER_ORDER = ("managed", "user", "project", "local")
# 密钥字段只报「是否配置」，绝不进生效值/来源链（架构红线：密钥不返回接口）
# 与 lead 拍板的 token 四元组命名对齐：字段名带这些子串的一律打码
_SECRET_WORDS = ("api_key", "token", "secret", "password")


def is_secret_key(key: str) -> bool:
    """键名是否属敏感字段；带 api_key/token/secret 的一律打码。"""
    lowered = key.lower()
    return any(word in lowered for word in _SECRET_WORDS)


@dataclass(frozen=True)
class EffectiveConfig:
    """一层层合并后的视图；source 指明每个值最终来自哪一层。"""

    values: dict[str, Any]
    source: dict[str, str]


def resolve_layers(
    layers: Mapping[str, Mapping[str, Any]], protected: Mapping[str, Any] | None = None
) -> EffectiveConfig:
    """按层顺序合并：后者覆盖前者；inherit 表示跟随上层，不写入结果。

    protected 是制度红线（managed 不可被下层覆盖），命中冲突时保留 managed 值，
    并把冲突交给 `find_conflicts` 报出，不在这里静默吞掉。
    """
    values: dict[str, Any] = {}
    source: dict[str, str] = {}
    protected = protected or {}
    for name in LAYER_ORDER:
        layer = layers.get(name, {})
        for key, value in layer.items():
            if value is None or value == INHERIT or is_secret_key(str(key)):
                continue
            if key in protected and name != "managed" and value != protected[key]:
                continue  # 制度红线优先，冲突另报
            values[key] = value
            source[key] = name
    return EffectiveConfig(values=values, source=source)


def find_conflicts(
    layers: Mapping[str, Mapping[str, Any]], protected: Mapping[str, Any] | None = None
) -> list[str]:
    """列出下层试图覆盖 managed 制度红线的冲突项。"""
    protected = protected or {}
    found: list[str] = []
    managed = layers.get("managed", {})
    for key, expected in protected.items():
        if key not in managed or managed[key] != expected:
            continue
        for name in LAYER_ORDER[1:]:
            layer = layers.get(name, {})
            if key in layer and layer[key] != expected:
                found.append(f"{key}：{name} 试图覆盖不可覆盖的 managed 规则")
    return found
