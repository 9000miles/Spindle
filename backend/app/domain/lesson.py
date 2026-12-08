"""经验候选与审核决策领域模型：执行角色只提交候选，总指挥审核后才写入。

纯数据、零框架依赖。候选来自任务运行但任务的结局（accepted/cancelled/escalated）
不影响它是否可审——审的是「这条经验有没有价值」，按候选自身的 status 走。
"""

from __future__ import annotations

from dataclasses import dataclass, field

# 审核去向
TARGET_ROLE_MEMORY = "role_memory"
TARGET_PROJECT_LESSON = "project_lesson"
TARGET_DISCARD = "discard"
TARGETS = frozenset({TARGET_ROLE_MEMORY, TARGET_PROJECT_LESSON, TARGET_DISCARD})

# 候选状态：待审 → 已决（应用成功才算 recorded，丢弃单列）
STATUS_PROPOSED = "proposed"
STATUS_DECIDED = "decided"
STATUS_RECORDED = "recorded"
STATUS_DISCARDED = "discarded"


class LessonError(ValueError):
    """经验候选或决策不合法。"""


@dataclass(frozen=True)
class LessonCandidate:
    """一条经验候选：场景、问题、有效做法、适用范围写进 content。"""

    id: str
    project_id: str
    task_id: str
    run_id: str
    role_id: str
    content: str
    suggested_target: str = ""
    status: str = STATUS_PROPOSED
    created_at: str = ""

    def validate(self) -> None:
        """内容不能为空；建议去向是提示而非命令，非法值只报错不猜。"""
        if not self.content.strip():
            raise LessonError("经验候选内容不能为空")
        if self.suggested_target and self.suggested_target not in TARGETS:
            raise LessonError(f"未知的经验去向：{self.suggested_target}")


@dataclass(frozen=True)
class LessonDecision:
    """总指挥对一条候选的裁决，理由必填，避免无声丢弃。"""

    candidate_id: str
    target: str
    reason: str
    decided_by: str = "commander"
    applied_run_id: str = ""
    created_at: str = ""

    def validate(self) -> None:
        if self.target not in TARGETS:
            raise LessonError(f"未知的经验去向：{self.target}")
        if not self.reason.strip():
            raise LessonError("审核理由不能为空：丢弃也要写清为什么")


def normalize_candidate_content(raw: str) -> str:
    """提交入口的归一化：去空白、拒空，长度设上限防止一次塞爆库。"""
    text = (raw or "").strip()
    if not text:
        raise LessonError("经验候选内容不能为空")
    if len(text) > 4000:
        raise LessonError("单条经验候选不能超过 4000 字")
    return text


__all__ = [
    "STATUS_DECIDED",
    "STATUS_DISCARDED",
    "STATUS_PROPOSED",
    "STATUS_RECORDED",
    "TARGET_DISCARD",
    "TARGET_PROJECT_LESSON",
    "TARGET_ROLE_MEMORY",
    "TARGETS",
    "LessonCandidate",
    "LessonDecision",
    "LessonError",
    "normalize_candidate_content",
]
