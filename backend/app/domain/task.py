"""任务：状态机与领域模型。

任务只能按状态机迁移，非法迁移直接报错；离开 supervising 的唯一合法前置是
supervision.reviewed（人取消除外）。这是编排层必须强制的规则，所以放在领域层。
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from typing import Any

# 状态
CREATED = "created"
ASSIGNED = "assigned"
RUNNING = "running"
SUBMITTED = "submitted"
REVIEWING = "reviewing"
SUPERVISING = "supervising"
AWAITING_HUMAN = "awaiting_human"
ACCEPTED = "accepted"
REWORK = "rework"
ESCALATED = "escalated"
BLOCKED = "blocked"
CANCELLED = "cancelled"

# 终态：不再迁移，也不再占资源
TERMINAL = (ACCEPTED, CANCELLED, ESCALATED)

# 允许的迁移；键是 from，值是可达的 to 集合
TRANSITIONS: dict[str, frozenset[str]] = {
    CREATED: frozenset({ASSIGNED, CANCELLED}),
    ASSIGNED: frozenset({RUNNING, BLOCKED, CANCELLED}),
    RUNNING: frozenset({SUBMITTED, BLOCKED, CANCELLED}),
    SUBMITTED: frozenset({REVIEWING, CANCELLED}),
    REVIEWING: frozenset({SUPERVISING, AWAITING_HUMAN, CANCELLED}),
    SUPERVISING: frozenset({REWORK, ASSIGNED, ESCALATED, CANCELLED}),
    AWAITING_HUMAN: frozenset({ACCEPTED, SUPERVISING, CANCELLED}),
    REWORK: frozenset({RUNNING, CANCELLED}),
    ESCALATED: frozenset({ASSIGNED, CANCELLED}),
    # blocked 是失败落点，不是死路：可进复盘，也可由派单人决定重跑（回到 assigned）
    BLOCKED: frozenset({SUPERVISING, ASSIGNED, CANCELLED}),
    ACCEPTED: frozenset(),
    CANCELLED: frozenset(),
}

# 这些目标状态必须有 supervision.reviewed 事件才能进入
NEEDS_SUPERVISION = frozenset({REWORK, ASSIGNED, ESCALATED})

# 失败自愈：角色先自己扛，重试到上限才惊动派单人。
# 2 次 / 30 秒的依据是偶发失败（超时、限流、锁租期）基本能自恢复，再多就是真问题，硬试只烧钱。
RETRY_LIMIT = 2
RETRY_DELAY_SECONDS = 30.0

# 执行时机：总指挥派活时自己判断，而不是一律指派即开工
DISPATCH_NOW = "now"  # 立刻开工
DISPATCH_PIGGYBACK = "piggyback"  # 捎带干：不立刻开工，等手头这批告一段落
DISPATCH_QUEUED = "queued"  # 排队：等显式触发或后续调度
DISPATCH_MODES = frozenset({DISPATCH_NOW, DISPATCH_PIGGYBACK, DISPATCH_QUEUED})

TITLE_LIMIT = 200
CRITERIA_LIMIT = 8000


class TaskError(ValueError):
    """任务相关的用户可见错误。"""


class IllegalTransition(TaskError):
    """状态机不允许的迁移。"""


@dataclass(frozen=True)
class Task:
    id: str
    project_id: str
    title: str
    state: str
    assignee_role_id: str | None = None
    reviewer_role_id: str | None = None
    dispatch_mode: str = DISPATCH_NOW
    acceptance_criteria: str = ""
    # 总指挥派单时留下的原文；任务详情给用户看，不是工具调用的 JSON
    dispatch_text: str = ""
    parent_task_id: str | None = None
    artifact_paths: tuple[str, ...] = ()
    summary: str = ""
    attempt: int = 1
    # 派单人：总指挥（"commander"）或某个角色 id；取消任务时通知送到它那里
    dispatched_by: str = "commander"
    created_at: str = ""
    updated_at: str = ""


def new_task_id() -> str:
    return f"task_{secrets.token_hex(6)}"


def can_transition(source: str, target: str) -> bool:
    return target in TRANSITIONS.get(source, frozenset())


def check_transition(source: str, target: str) -> None:
    """非法迁移立刻报错，让编排层的 bug 暴露而不是静默写脏状态。"""
    if source not in TRANSITIONS:
        raise IllegalTransition(f"未知状态：{source}")
    if target not in TRANSITIONS[source]:
        raise IllegalTransition(f"任务不能从 {source} 迁移到 {target}")


def normalize_dispatch_mode(mode: str | None) -> str:
    """派活方式必须三选一；缺省按「立刻开工」，非法值报错而不是静默当排队。"""
    if mode is None or str(mode).strip() == "":
        return DISPATCH_NOW
    value = str(mode).strip()
    if value not in DISPATCH_MODES:
        raise TaskError(f"未知的执行时机：{value}")
    return value


def should_retry(attempt: int) -> bool:
    """失败后还能不能再试一次：attempt 是已尝试次数，重试到上限就不再自动跑。

    判定放领域层，调度层与编排层用同一把尺子，避免两处各算一遍算错。
    """
    return attempt <= RETRY_LIMIT


def normalize_title(title: str) -> str:
    cleaned = (title or "").strip()
    if not cleaned:
        raise TaskError("任务标题不能为空")
    if len(cleaned) > TITLE_LIMIT:
        return cleaned[:TITLE_LIMIT] + "…"
    return cleaned


def normalize_criteria(text: str) -> str:
    """验收标准在指派时冻结；空标准意味着无法验收，所以直接拒绝。"""
    cleaned = (text or "").strip()
    if not cleaned:
        raise TaskError("验收标准不能为空")
    if len(cleaned) > CRITERIA_LIMIT:
        raise TaskError(f"验收标准不能超过 {CRITERIA_LIMIT} 字")
    return cleaned


@dataclass(frozen=True)
class TaskEvent:
    """状态变更记录；from/to/操作者/原因四件套缺一不可。"""

    state: str
    actor_type: str
    actor_id: str | None = None
    reason: str = ""
    payload: dict[str, Any] = field(default_factory=dict)


__all__ = [
    "ACCEPTED",
    "ASSIGNED",
    "AWAITING_HUMAN",
    "BLOCKED",
    "CANCELLED",
    "CREATED",
    "DISPATCH_MODES",
    "DISPATCH_NOW",
    "DISPATCH_PIGGYBACK",
    "DISPATCH_QUEUED",
    "ESCALATED",
    "NEEDS_SUPERVISION",
    "REVIEWING",
    "RETRY_DELAY_SECONDS",
    "RETRY_LIMIT",
    "REWORK",
    "RUNNING",
    "SUBMITTED",
    "SUPERVISING",
    "TERMINAL",
    "TRANSITIONS",
    "IllegalTransition",
    "Task",
    "TaskError",
    "can_transition",
    "check_transition",
    "new_task_id",
    "normalize_dispatch_mode",
    "normalize_criteria",
    "normalize_title",
    "should_retry",
]
