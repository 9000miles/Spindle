"""模型接入层的 token 统一账本。

一次模型调用记一条 `model.usage`：token 四元组 + 四维标签。M3 规划里账本最终
落运行时库 `token_usage` 表；但 DB/schema 由另一路在改，这里先用内存账本占好
接口，后续把 record 换成写库即可，调用方不用改。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.core.clock import now_iso

MODEL_USAGE_EVENT = "model.usage"


@dataclass(frozen=True)
class TokenUsage:
    """token 四元组。token_in 是账单口径的 prompt 总量，cache_read 是其中命中缓存的部分。"""

    token_in: int = 0
    token_out: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def total(self) -> int:
        return self.token_in + self.token_out


@dataclass(frozen=True)
class UsageTags:
    """四维归属标签；缺失维度留 None，不报错（bootstrap 等调用天然没有标签）。"""

    project_id: str | None = None
    role_id: str | None = None
    task_id: str | None = None
    session_id: str | None = None


def _as_int(value: Any) -> int:
    """供应商可能给 None、浮点或字符串，统一成非负整数；异常值当 0。"""
    if value is None or isinstance(value, bool):
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _flatten_usage(raw: dict[str, Any]) -> dict[str, Any]:
    """把usage的各层字典拍平成一张查找表；外层键覆盖嵌套键，避免同名字段冲突。"""
    flat: dict[str, Any] = {}
    for key in (
        "usage",
        "token_usage",
        "prompt_tokens_details",
        "input_token_details",
        "completion_tokens_details",
        "output_token_details",
    ):
        nested = raw.get(key)
        if isinstance(nested, dict):
            for name, value in nested.items():
                flat.setdefault(name, value)
    for name, value in raw.items():
        if not isinstance(value, dict):
            flat[name] = value  # 显式写在最外层的字段优先
    return flat


def _pick(flat: dict[str, Any], *keys: str) -> Any:
    """按优先级取第一个非 None 的字段；兼容 OpenAI 与 LangChain 两套命名。"""
    for key in keys:
        if key in flat and flat[key] is not None:
            return flat[key]
    return 0


def parse_token_usage(raw: Any) -> TokenUsage:
    """把供应商 usage 解析成四元组；缓存字段缺失一律记 0。

    同时吃 OpenAI 形状（prompt_tokens + prompt_tokens_details.cached_tokens）
    与 LangChain 形状（input_tokens + input_token_details.cache_read/cache_creation）。
    """
    if not isinstance(raw, dict):
        return TokenUsage()
    flat = _flatten_usage(raw)
    return TokenUsage(
        token_in=_as_int(_pick(flat, "token_in", "input_tokens", "prompt_tokens")),
        token_out=_as_int(_pick(flat, "token_out", "output_tokens", "completion_tokens")),
        cache_read_tokens=_as_int(
            _pick(flat, "cache_read_tokens", "cache_read", "cached_tokens", "cache_read_input_tokens")
        ),
        cache_write_tokens=_as_int(
            _pick(flat, "cache_write_tokens", "cache_creation", "cache_creation_input_tokens")
        ),
    )


class UsageLedger:
    """内存账本：一次调用一条 model.usage 记录，供后续聚合与查询。

    shortcut: 只存内存、进程退出即丢；P1 落 token_usage 表时把 record 换成写库即可，
    记录字典的形状已经按事件 payload 对齐。
    """

    def __init__(self) -> None:
        self._records: list[dict[str, Any]] = []

    def record(
        self,
        usage: TokenUsage,
        tags: UsageTags,
        *,
        model: str = "",
        event_type: str = MODEL_USAGE_EVENT,
    ) -> dict[str, Any]:
        """记一条用量并返回它；字段命名对外沿用 token_in/token_out。"""
        entry: dict[str, Any] = {
            "type": event_type,
            "token_in": usage.token_in,
            "token_out": usage.token_out,
            "cache_read_tokens": usage.cache_read_tokens,
            "cache_write_tokens": usage.cache_write_tokens,
            "project_id": tags.project_id,
            "role_id": tags.role_id,
            "task_id": tags.task_id,
            "session_id": tags.session_id,
            "model": model,
            "created_at": now_iso(),
        }
        self._records.append(entry)
        return entry

    def query(
        self,
        *,
        project_id: str | None = None,
        role_id: str | None = None,
        task_id: str | None = None,
        session_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """按四维标签筛选；不传的维度不过滤，全部为空即返回全部。"""
        filters = {
            "project_id": project_id,
            "role_id": role_id,
            "task_id": task_id,
            "session_id": session_id,
        }
        return [
            row
            for row in self._records
            if all(wanted is None or row[key] == wanted for key, wanted in filters.items())
        ]

    def all(self) -> list[dict[str, Any]]:
        """返回全部记录的副本，避免外部改动内部账本。"""
        return list(self._records)

    def clear(self) -> None:
        """清空账本，给测试与重跑用。"""
        self._records.clear()


# 进程内唯一账本；模型接入层各处与查询接口共用这一份。
default_ledger = UsageLedger()


def record_usage(
    usage: TokenUsage,
    tags: UsageTags,
    *,
    model: str = "",
    event_type: str = MODEL_USAGE_EVENT,
) -> dict[str, Any]:
    """记一条用量到默认账本；公开给模型接入层内部调用。"""
    return default_ledger.record(usage, tags, model=model, event_type=event_type)


def query_usage(
    *,
    project_id: str | None = None,
    role_id: str | None = None,
    task_id: str | None = None,
    session_id: str | None = None,
) -> list[dict[str, Any]]:
    """按四维标签在默认账本里查记录。"""
    return default_ledger.query(
        project_id=project_id,
        role_id=role_id,
        task_id=task_id,
        session_id=session_id,
    )


def clear_usage() -> None:
    """清空默认账本。"""
    default_ledger.clear()


__all__ = [
    "MODEL_USAGE_EVENT",
    "TokenUsage",
    "UsageTags",
    "UsageLedger",
    "default_ledger",
    "parse_token_usage",
    "record_usage",
    "query_usage",
    "clear_usage",
]
