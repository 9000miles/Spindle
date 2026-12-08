"""上级复盘领域模型：检查不通过或人驳回后，离开 supervising 前必须有的复盘结论。

纯数据、零框架依赖。四项固定，决定直接对应状态机目标状态，
由编排层校验后调用 transition 落库，模型不能自己改状态。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.task import ASSIGNED, ESCALATED, REWORK

# 复盘后的三种决定；值就是状态机目标，避免多一层映射出错
DECIDE_REWORK = REWORK
DECIDE_REASSIGN = ASSIGNED
DECIDE_ESCALATE = ESCALATED
DECISIONS = frozenset({DECIDE_REWORK, DECIDE_REASSIGN, DECIDE_ESCALATE})


class SupervisionError(ValueError):
    """复盘结论不合法（缺项、决定不对）。"""


@dataclass(frozen=True)
class SupervisionReview:
    """上级对四项管理问题的复盘；决定必须是三种之一。"""

    task_definition: str = ""
    assignment: str = ""
    support: str = ""
    organization: str = ""
    conclusion: str = ""
    decision: str = DECIDE_REWORK

    def validate(self) -> None:
        """决定必须是合法目标；四项可空但要求至少写一句结论，防止空复盘。"""
        if self.decision not in DECISIONS:
            raise SupervisionError(f"未知的复盘决定：{self.decision}")
        if not self.conclusion.strip():
            raise SupervisionError("复盘结论不能为空")

    def to_payload(self) -> dict[str, str]:
        """写入 supervision.reviewed 事件的 payload；事件是复盘的唯一真相源。"""
        return {
            "task_definition": self.task_definition,
            "assignment": self.assignment,
            "support": self.support,
            "organization": self.organization,
            "conclusion": self.conclusion,
            "decision": self.decision,
        }


__all__ = [
    "DECIDE_ESCALATE",
    "DECIDE_REASSIGN",
    "DECIDE_REWORK",
    "DECISIONS",
    "SupervisionError",
    "SupervisionReview",
]
