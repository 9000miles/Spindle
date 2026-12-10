"""模型接入层的 token 统一账本。

一次模型调用记一条 `model.usage` 事件：token 四元组落在 events 表的四个
token 列，四维标签落在同表的 project_id/role_id/task_id/session_id 列。事件
是运行态单一真相源，进程退出不丢；模型接入层是唯一记账出口，调用方只经
to_chat_model(tags=...) 传标签。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.storage.events import EventStore

MODEL_USAGE_EVENT = "model.usage"
# events.project_id 是 NOT NULL；ping/bootstrap 等无归属调用落到这个占位项目，
# SSE 按真实项目 id 过滤，占位事件不会串进任何项目的对话。
GLOBAL_USAGE_PROJECT = "__global__"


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
    """把 token 用量写进事件流；事件是运行态单一真相源，重启后仍可查。"""

    def __init__(self, store: EventStore) -> None:
        self._store = store

    def record(
        self,
        usage: TokenUsage,
        tags: UsageTags,
        *,
        model: str = "",
        event_type: str = MODEL_USAGE_EVENT,
    ) -> dict[str, Any]:
        """记一条用量事件并返回它；token 四元组落 events 表已有的四列。"""
        return self._store.append(
            project_id=tags.project_id or GLOBAL_USAGE_PROJECT,
            type=event_type,
            actor_type="model",
            actor_id=model or None,
            role_id=tags.role_id,
            task_id=tags.task_id,
            session_id=tags.session_id,
            payload={"model": model},
            tokens_in=usage.token_in,
            tokens_out=usage.token_out,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
        )

    def query(
        self,
        *,
        project_id: str | None = None,
        role_id: str | None = None,
        task_id: str | None = None,
        session_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """按四维标签在事件流里查用量；不传的维度不过滤。"""
        rows = self._store.for_type(
            MODEL_USAGE_EVENT,
            project_id=project_id,
            role_id=role_id,
            task_id=task_id,
            session_id=session_id,
        )
        return [_to_usage_entry(row) for row in rows]


def _to_usage_entry(row: dict[str, Any]) -> dict[str, Any]:
    """把 events 行转成对外的用量字典，字段名沿用记账口径。"""
    payload = row.get("payload") or {}
    return {
        "type": row.get("type"),
        "token_in": row.get("tokens_in", 0),
        "token_out": row.get("tokens_out", 0),
        "cache_read_tokens": row.get("cache_read_tokens", 0),
        "cache_write_tokens": row.get("cache_write_tokens", 0),
        "project_id": row.get("project_id"),
        "role_id": row.get("role_id"),
        "task_id": row.get("task_id"),
        "session_id": row.get("session_id"),
        "model": payload.get("model", ""),
        "created_at": row.get("created_at"),
    }


def configure_usage_ledger(store: EventStore) -> None:
    """用运行时库初始化默认账本；在应用 lifespan 里调用一次。"""
    global default_ledger
    default_ledger = UsageLedger(store)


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
    """按四维标签查用量记录。"""
    return default_ledger.query(
        project_id=project_id,
        role_id=role_id,
        task_id=task_id,
        session_id=session_id,
    )


def _default_store() -> EventStore:
    """测试/独立脚本没走 lifespan 时给一个临时库，保证记账不炸。"""
    from app.core.config import load_settings

    return EventStore(load_settings().state_db)


default_ledger = UsageLedger(_default_store())


__all__ = [
    "MODEL_USAGE_EVENT",
    "GLOBAL_USAGE_PROJECT",
    "TokenUsage",
    "UsageTags",
    "UsageLedger",
    "default_ledger",
    "configure_usage_ledger",
    "parse_token_usage",
    "record_usage",
    "query_usage",
]
