"""检查结论领域模型：检查角色的验收结果。

纯数据、零框架依赖。检查角色只产出结构化结论，绝不直接改任务状态——
状态迁移由编排层根据 passed 决定，保证「验收标准冻结、检查≠执行」不被绕过。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ReviewResult:
    """一次检查的结论；passed 决定任务进 awaiting_human 还是 supervising。"""

    passed: bool
    summary: str = ""
    issues: list[str] = field(default_factory=list)
    # 检查角色声明实际核对过的产物路径；编排层据此做确定性兜底校验，杜绝空口通过
    checked_artifacts: list[str] = field(default_factory=list)


class ReviewNotSubmitted(ValueError):
    """检查角色没有调用 submit_review；宁可停在检查中，也不默认通过。"""


__all__ = ["ReviewNotSubmitted", "ReviewResult"]
