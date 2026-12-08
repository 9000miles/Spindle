"""执行角色运行时：把一条任务交给某个角色跑完，并等它显式提交。

与总指挥的区别只有三点：系统提示词来自角色定义与任务本身；文件工具放开写，
但写范围由 role.yaml 的 boundaries.write 决定；必须调用 submit_result 才算提交，
不调用就一直停在 running——宁可卡住让人看见，也不要假装干完了。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage
from langchain_core.tools import BaseTool, tool

from app.bootstrap.schema import Framework, FrameworkError, load_framework
from app.domain.task import Task
from app.models.config import ResolvedModel
from app.runtime.agent import MAX_STEPS, EventSink, run

# 角色提示词的骨架；只讲规则，不含任何组织模板
SYSTEM_PROMPT = """你是 {title}（角色 id：{role_id}），在项目「{project_name}」里工作。

## 你的职责
{mission}

## 你的写边界
{write_scope}

除上面列出的路径外一律不可写；越界写入会被系统拒绝，重试无用。
框架元数据（{spindle_dir}/ 下的组织树、角色定义）永远不可写。

## 当前任务
任务 id：{task_id}
标题：{title_of_task}
验收标准：
{criteria}

## 怎么算干完
动手前先读相关文件，确认理解正确再改。干完后必须调用 submit_result 提交：
summary 写你做了什么、改动了哪些文件、还有哪些没做；artifacts 列出产物路径。
有值得沉淀的经验时一并放 lessons（场景、问题、有效做法、适用范围写清楚）；
没有就留空。经验只是候选，由总指挥审核后决定去向，你不能直接写记忆或教训文件。
不调用 submit_result 视为没提交，任务会一直停在运行中。
{memory}"""

# 角色独立对话的提示词：不带任务上下文与提交工具，只让角色以自己的身份聊天。
DIALOG_PROMPT = """你是 {title}（角色 id：{role_id}），在项目「{project_name}」里与人对话。
以这个角色的身份、口吻和职责回答问题；你不是总指挥，也不要替总指挥派活。
对话中你只能读项目文件，不能写任何文件——要改框架或派任务，请说明应由总指挥处理。

## 你的职责
{mission}
{memory}
## 总指挥本轮指示
总指挥已看过这轮对话，给你的指示如下。按它组织你的回答，但不要复述指示本身，也不要说"总指挥让我"：
{directive}"""

NO_BOUNDARY = "（未声明写边界，本任务只能读，不能写任何文件）"

SUBMIT_TOOL = "submit_result"


@dataclass
class TaskRun:
    """一次任务运行的结果；submitted 为假表示角色没提交。"""

    final_text: str = ""
    submitted: bool = False
    summary: str = ""
    artifact_paths: list[str] = field(default_factory=list)
    lesson_candidates: list[str] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)


def run_task(
    model: ResolvedModel | BaseChatModel,
    *,
    project_dir: Path,
    task: Task,
    role_id: str,
    messages: Sequence[BaseMessage] | None = None,
    on_event: EventSink | None = None,
) -> TaskRun:
    """跑一条任务；role 必须在框架里存在，否则抛错而不是猜一个默认角色。"""
    framework = load_framework(project_dir)
    role = framework.role(role_id)
    write_paths = _write_paths(role.definition)
    prompt = build_prompt(
        framework=framework,
        task=task,
        role_id=role_id,
        title=role.title,
        write_paths=write_paths,
        project_dir=project_dir,
    )

    result = TaskRun()

    @tool(SUBMIT_TOOL)
    def submit_result(
        summary: str,
        artifacts: list[str] | None = None,
        lessons: list[str] | None = None,
    ) -> str:
        """提交任务结果。lessons 是经验候选列表，由总指挥审核，不能直接写记忆。"""
        text = (summary or "").strip()
        if not text:
            raise ValueError("summary 不能为空：写清做了什么、改了哪些文件、还有什么没做")
        result.submitted = True
        result.summary = text
        result.artifact_paths = [p.replace("\\", "/") for p in (artifacts or [])]
        result.lesson_candidates = [(item or "").strip() for item in (lessons or []) if (item or "").strip()]
        return "已提交。"

    history = list(messages) if messages else [HumanMessage(content=f"开始执行任务：{task.title}")]
    agent_run = run(
        model,
        project_dir=project_dir,
        system_prompt=prompt,
        messages=history,
        tools=[submit_result],
        max_steps=MAX_STEPS,
        write_paths=write_paths,
        on_event=on_event,
    )
    result.final_text = agent_run.final_text
    result.events = agent_run.events
    return result


def build_prompt(
    *,
    framework: Framework,
    task: Task,
    role_id: str,
    title: str,
    write_paths: Sequence[str],
    project_dir: Path,
) -> str:
    """拼角色提示词；只放当前角色自己的定义与当前任务，不泄漏别的角色。"""
    definition = framework.role(role_id).definition
    mission = str(definition.get("mission") or "（角色定义未写 mission）").strip()
    scope = "\n".join(f"- {path}" for path in write_paths) if write_paths else NO_BOUNDARY
    return SYSTEM_PROMPT.format(
        title=title,
        role_id=role_id,
        project_name=framework.project.get("name") or project_dir.name,
        mission=mission,
        write_scope=scope,
        spindle_dir=".spindle",
        task_id=task.id,
        title_of_task=task.title,
        criteria=task.acceptance_criteria or "（未写验收标准，按任务标题判断）",
        memory=_memory_section(project_dir, role_id),
    )


def build_dialog_prompt(*, project_dir: Path, role_id: str, directive: str = "") -> str:
    """构建角色对话提示词；角色必须真实存在，否则抛错而不是退化为总指挥。"""
    try:
        framework = load_framework(project_dir)
    except FrameworkError as exc:
        raise FrameworkError(f"角色对话需要有效的项目框架：{exc}") from exc
    role = framework.role(role_id)
    if role is None:
        raise FrameworkError(f"角色不存在：{role_id}")
    mission = str(role.definition.get("mission") or "（角色定义未写 mission）").strip()
    return DIALOG_PROMPT.format(
        title=role.title,
        role_id=role_id,
        project_name=framework.project.get("name") or project_dir.name,
        mission=mission,
        memory=_memory_section(project_dir, role_id),
        directive=directive.strip() or "（本轮总指挥没有额外指示，按你的职责回答。）",
    )


def run_dialog(
    model: ResolvedModel | BaseChatModel,
    *,
    project_dir: Path,
    role_id: str,
    messages: Sequence[BaseMessage],
    directive: str = "",
    on_event: EventSink | None = None,
) -> str:
    """跑一轮角色对话：只读人格，不挂任务工具；按总指挥本轮指示组织回答。"""
    from app.runtime.agent import run

    result = run(
        model,
        project_dir=project_dir,
        system_prompt=build_dialog_prompt(
            project_dir=project_dir, role_id=role_id, directive=directive
        ),
        messages=messages,
        on_event=on_event,
    )
    return result.final_text


def _memory_section(project_dir: Path, role_id: str) -> str:
    """有记忆才附上，避免每次运行都塞一段「你没有记忆」。"""
    path = project_dir / ".spindle" / "roles" / role_id / "MEMORY.md"
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    if not text:
        return ""
    return f"\n## 你的记忆\n{text}\n"


def _write_paths(definition: dict[str, Any]) -> list[str]:
    """从 role.yaml 的 boundaries.write 取写边界；缺省即不可写。"""
    boundaries = definition.get("boundaries") or {}
    if not isinstance(boundaries, dict):
        return []
    raw = boundaries.get("write") or []
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw]


def make_submit_tool() -> BaseTool:  # pragma: no cover - 供测试断言工具名
    @tool(SUBMIT_TOOL)
    def submit_result(
        summary: str,
        artifacts: list[str] | None = None,
        lessons: list[str] | None = None,
    ) -> str:
        """提交本次任务结果。"""
        return "已提交。"

    return submit_result


__all__ = [
    "SUBMIT_TOOL",
    "SYSTEM_PROMPT",
    "TaskRun",
    "build_dialog_prompt",
    "build_prompt",
    "run_dialog",
    "run_task",
]
