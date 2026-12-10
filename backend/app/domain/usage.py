"""用量快照：把事件流里的用量记录聚合成给用户看的一屏读数。

纯逻辑，不依赖 Web 框架、Agent 框架与数据库；只吃「用量记录字典列表」，
数据从哪来由编排层决定。这样阈值判定与聚合口径可以单独单测。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# 占用率分档：到 70% 变黄、90% 变红，提醒用户考虑压缩。
WARNING_PCT = 70.0
CRITICAL_PCT = 90.0
# shortcut: 窗口上限先用固定默认值，等模型接入层能报真实上下文窗口时再接上。
DEFAULT_WINDOW_LIMIT = 128_000


def usage_level(utilization_pct: float) -> str:
    """按占用百分比判定预警档位：normal / warning / critical。"""
    if utilization_pct >= CRITICAL_PCT:
        return "critical"
    if utilization_pct >= WARNING_PCT:
        return "warning"
    return "normal"


@dataclass
class UsageSnapshot:
    """一次查询的用量读数；四元组与落库口径一致，占用率按总量对窗口算。"""

    token_in: int = 0
    token_out: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    window_limit: int = DEFAULT_WINDOW_LIMIT
    by_role: dict[str, int] = field(default_factory=dict)
    by_session: dict[str, int] = field(default_factory=dict)
    captured_at: str | None = None

    @property
    def total(self) -> int:
        return self.token_in + self.token_out

    @property
    def utilization_pct(self) -> float:
        """窗口占用率；窗口上限缺失或非法时按 0 处理，不除零。"""
        if self.window_limit <= 0:
            return 0.0
        return round(self.total / self.window_limit * 100, 1)

    @property
    def level(self) -> str:
        return usage_level(self.utilization_pct)

    def to_dict(self) -> dict[str, Any]:
        """转成前端能直接消费的字典；分组字典保留原样。"""
        return {
            "token_in": self.token_in,
            "token_out": self.token_out,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "total": self.total,
            "window_limit": self.window_limit,
            "utilization_pct": self.utilization_pct,
            "level": self.level,
            "by_role": dict(self.by_role),
            "by_session": dict(self.by_session),
            "captured_at": self.captured_at,
        }


def _entry_total(entry: dict[str, Any]) -> int:
    """从一条用量记录取增量；字段缺失按 0，避免脏数据把聚合搞崩。"""
    token_in = int(entry.get("token_in") or 0)
    token_out = int(entry.get("token_out") or 0)
    return token_in + token_out


def build_snapshot(
    entries: list[dict[str, Any]],
    *,
    window_limit: int = DEFAULT_WINDOW_LIMIT,
    captured_at: str | None = None,
) -> UsageSnapshot:
    """把用量记录聚合成快照：四元组求和，按角色/会话分组累计总量。

    cache 两列是 token_in 的细分子集，单独展示但不重复计入 total。
    """
    snapshot = UsageSnapshot(window_limit=window_limit, captured_at=captured_at)
    for entry in entries:
        snapshot.token_in += int(entry.get("token_in") or 0)
        snapshot.token_out += int(entry.get("token_out") or 0)
        snapshot.cache_read_tokens += int(entry.get("cache_read_tokens") or 0)
        snapshot.cache_write_tokens += int(entry.get("cache_write_tokens") or 0)
        total = _entry_total(entry)
        if role := entry.get("role_id"):
            snapshot.by_role[str(role)] = snapshot.by_role.get(str(role), 0) + total
        if session := entry.get("session_id"):
            snapshot.by_session[str(session)] = snapshot.by_session.get(str(session), 0) + total
    return snapshot


def history_points(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按发生顺序给出用量时间序列，每条带累计值，供前端画线。"""
    points: list[dict[str, Any]] = []
    cumulative = 0
    for entry in entries:
        cumulative += _entry_total(entry)
        points.append(
            {
                "created_at": entry.get("created_at"),
                "token_in": int(entry.get("token_in") or 0),
                "token_out": int(entry.get("token_out") or 0),
                "cache_read_tokens": int(entry.get("cache_read_tokens") or 0),
                "cache_write_tokens": int(entry.get("cache_write_tokens") or 0),
                "total": _entry_total(entry),
                "cumulative": cumulative,
            }
        )
    return points


__all__ = [
    "DEFAULT_WINDOW_LIMIT",
    "WARNING_PCT",
    "CRITICAL_PCT",
    "UsageSnapshot",
    "build_snapshot",
    "history_points",
    "usage_level",
]
