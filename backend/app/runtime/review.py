"""检查角色运行时：只读项目，按冻结的验收标准产出结构化检查结论。

与执行角色的区别：全程只读（write_paths=None），且只认 submit_review 工具调用；
模型说"检查通过"不算，必须显式提交结构化结论，避免口头通过绕过验收门禁。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage
from langchain_core.tools import tool

from app.bootstrap.schema import load_framework
from app.domain.review import ReviewNotSubmitted, ReviewResult
from app.domain.task import Task
from app.models.config import ResolvedModel
from app.runtime.agent import MAX_STEPS, EventSink, run

SUBMIT_REVIEW_TOOL = "submit_review"

SYSTEM_PROMPT = """你是 {title}（角色 id：{role_id}），负责检查一个任务是否达标。

## 你的立场
你是检查角色，不是执行角色。只读项目文件，不修改任何东西；发现问题写进结论，不要自己动手修。

## 任务
标题：{task_title}
验收标准（指派时已冻结，不可更改）：
{criteria}

执行角色的提交说明：
{summary}

产出文件：
{artifacts}

## 怎么算完成
动手检查：逐个读产出文件，逐条对照验收标准。注意任务标题和验收标准里点名的**产物位置**
（如"项目根目录""src/ 下"）是硬性要求：只看文件名和内容不算达标，必须确认产物在要求的位置。
查完必须调用 submit_review 提交结论：
passed 为 true 表示全部达标，false 表示有不达标项；
summary 写检查结论；issues 列出不达标项（通过时给空数组）；
checked_artifacts 列出你实际打开核对过的产物路径（相对项目根，如 src/hello.txt）。
执行角色报了产物就必须逐条核对并在 checked_artifacts 里列出；核对过但不存在的路径不能报通过。
不调用 submit_review 视为未检查，任务会一直停在检查中。"""


@dataclass
class ReviewRun:
    """一次检查运行的结果。"""

    result: ReviewResult | None = None
    events: list[dict[str, Any]] | None = None


def run_review(
    model: ResolvedModel | BaseChatModel,
    *,
    project_dir: Path,
    task: Task,
    role_id: str,
    on_event: EventSink | None = None,
) -> ReviewRun:
    """跑一轮检查；检查角色必须存在于框架里，否则抛错而不是退化成默认评审。"""
    framework = load_framework(project_dir)
    role = framework.role(role_id)
    if role is None:
        raise ValueError(f"检查角色不存在：{role_id}")

    result = ReviewRun()

    @tool(SUBMIT_REVIEW_TOOL)
    def submit_review(
        passed: bool,
        summary: str,
        issues: list[str] | None = None,
        checked_artifacts: list[str] | None = None,
    ) -> str:
        """提交检查结论。passed：是否达标；summary：结论；issues：不达标项；checked_artifacts：实际核对过的产物路径。"""
        result.result = ReviewResult(
            passed=bool(passed),
            summary=str(summary or "").strip(),
            issues=[str(issue) for issue in (issues or [])],
            checked_artifacts=[str(p) for p in (checked_artifacts or [])],
        )
        return "已提交检查结论。"

    prompt = SYSTEM_PROMPT.format(
        title=role.title,
        role_id=role_id,
        task_title=task.title,
        criteria=task.acceptance_criteria or "（未写验收标准）",
        summary=task.summary or "（执行角色未写提交说明）",
        artifacts="\n".join(task.artifact_paths) or "（无产出文件）",
    )
    history: Sequence[BaseMessage] = [HumanMessage(content=f"开始检查任务：{task.title}")]
    agent_run = run(
        model,
        project_dir=project_dir,
        system_prompt=prompt,
        messages=history,
        tools=[submit_review],
        max_steps=MAX_STEPS,
        write_paths=None,  # 检查角色全程只读
        on_event=on_event,
    )
    result.events = agent_run.events
    if result.result is None:
        raise ReviewNotSubmitted("检查角色没有调用 submit_review")
    return result


__all__ = ["ReviewRun", "run_review"]
