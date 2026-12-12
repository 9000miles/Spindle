"""执行角色运行时：把一条任务交给某个角色跑完，并等它显式提交。

与总指挥的区别只有三点：系统提示词来自角色定义与任务本身；文件工具放开写，
但写范围由 role.yaml 的 boundaries.write 决定；必须调用 submit_result 才算提交，
不调用就一直停在 running——宁可卡住让人看见，也不要假装干完了。

每个角色都是自己子树的负责人，所以运行里也挂派活工具：能给树下的人建任务，
派单人记成自己，结果默认回到自己这里验收。范围校验在编排层（TaskPort），
这里只把参数原样递过去，运行时不做第二套规则。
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
from app.models.usage import UsageTags
from app.runtime.agent import MAX_STEPS, EventSink, run

# 派活端口：由编排层注入，运行时只提结构化参数，不碰数据库
DispatchPort = Any

# 角色提示词的骨架；只讲规则，不含任何组织模板
SYSTEM_PROMPT = """你是 {title}（角色 id：{role_id}），在项目「{project_name}」里工作。

## 你的职责
{mission}

## 你的写边界
{write_scope}

除上面列出的路径外一律不可写；越界写入会被系统拒绝，重试无用。
框架元数据（{spindle_dir}/ 下的组织树、角色定义）永远不可写。
新建文件请直接用 write_file 写到上面列出的业务路径下；项目根用 / 表示，不要把文件写到 .spindle/ 或试探框架目录。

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
{dispatch}{memory}"""

# 派活说明：只在角色确有下级时出现，避免没下属的角色读到一段空规则
DISPATCH_SECTION = """
## 带人
你是 {title} 这个岗位的负责人，可以给自己树下的角色派活（{subordinates}）：
先 list_my_team 确认有哪些人，再用 create_task 建任务并指派。
验收标准要写清怎么算干完；检查角色默认就是你自己，除非你指定树内另一个人。
同角色一次只跑一条：dispatch_mode 用 now 插队（排队首）、queued 排队（排队尾）、piggyback 捎带（顺手做、也排队首）、remember 记着（不自动开工）。
只给自己树下的人派活，跨团队的需求要交给共同上级。
任务有先后依赖时，给 create_task 传 depends_on（上游任务 id 列表）；上游没验收通过，下游自动等待。
"""

# 角色独立对话的提示词：以自己的身份聊天，能看自己任务、按要求改，但不替总指挥派活。
DIALOG_PROMPT = """你是 {title}（角色 id：{role_id}），在项目「{project_name}」里与人对话。
以这个角色的身份、口吻和职责回答问题；你不是总指挥，也不要替总指挥派活。
对话中你只能读项目文件，不能写任何文件——要改框架，请说明应由总指挥处理。

## 你的职责
{mission}
{memory}
## 任务工具
你可以用 list_my_tasks 看自己（和你下属）的任务清单，回答人关于进度的问题。
如果人要求调整某条任务的要求（验收标准、派活说明）或让它马上做，用 revise_task，
并写明 reason。人和上级（含总指挥）都有权改，运行中也能改，改了下一轮生效。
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
    dispatch: DispatchPort | None = None,
    tags: UsageTags | None = None,
    on_event: EventSink | None = None,
) -> TaskRun:
    """跑一条任务；role 必须在框架里存在，否则抛错而不是猜一个默认角色。

    dispatch 为空表示这个角色没有派活能力（例如框架里没有下级）；此时不挂
    create_task，免得模型看到工具却用不了。
    """
    framework = load_framework(project_dir)
    role = framework.role(role_id)
    write_paths = _write_paths(role.definition)
    team = framework.descendants(role_id)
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

    tools: list[BaseTool] = [submit_result]
    if dispatch is not None and team:
        tools.extend(_team_tools(dispatch, role_id, role.title, framework))

    history = list(messages) if messages else [HumanMessage(content=f"开始执行任务：{task.title}")]
    agent_run = run(
        model,
        project_dir=project_dir,
        system_prompt=prompt,
        messages=history,
        tools=tools,
        max_steps=MAX_STEPS,
        write_paths=write_paths,
        tags=tags,
        on_event=on_event,
    )
    result.final_text = agent_run.final_text
    result.events = agent_run.events
    return result


def _team_tools(
    dispatch: DispatchPort, role_id: str, title: str, framework: Framework
) -> list[BaseTool]:
    """给有下级的角色挂派活工具：范围与默认检查角色都由编排层判定。"""

    @tool("list_my_team")
    def list_my_team() -> list[dict[str, str]]:
        """列出你能派活的角色（你的直属与隔级下属，不含你自己）。"""
        ids = framework.descendants(role_id)
        return [
            {"id": role.id, "title": role.title}
            for role in framework.roles
            if role.id in ids
        ]

    @tool("create_task")
    def create_task(
        title: str,
        acceptance_criteria: str,
        assignee_role_id: str,
        dispatch_mode: str = "now",
        dispatch_text: str = "",
        depends_on: list[str] | None = None,
    ) -> dict[str, Any]:
        """给自己树下的角色建任务并指派；检查角色默认是你自己。

        Args:
            title: 任务标题
            acceptance_criteria: 验收标准，指派后冻结
            assignee_role_id: 执行角色，必须在你树下（先 list_my_team）
            dispatch_mode: now 插队 / queued 排队 / piggyback 捎带 / remember 记着（同角色一次只跑一条）
            dispatch_text: 给人看的派活说明
            depends_on: 前置任务 id 列表，全部验收通过后本任务才起跑；留空表示无依赖
        """
        clean_title = str(title or "").strip()
        clean_criteria = str(acceptance_criteria or "").strip()
        if not clean_title or not clean_criteria:
            return {"error": "title 与 acceptance_criteria 都不能为空"}
        try:
            created = dispatch.create(
                title=clean_title,
                acceptance_criteria=clean_criteria,
                assignee_role_id=str(assignee_role_id or "").strip(),
                dispatch_mode=dispatch_mode,
                dispatch_text=dispatch_text,
                dispatched_by=role_id,
                depends_on=depends_on,
            )
        except Exception as exc:  # noqa: BLE001 - 编排层错误原样回给模型，让它改参数
            return {"error": str(exc)}
        return {
            "task_id": created["id"],
            "state": created["state"],
            "note": f"已派给 {assignee_role_id}",
            "depends_on": created.get("depends_on", []),
        }

    return [list_my_team, create_task]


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
    team = [
        f"{role.title}（{role.id}）"
        for role in framework.roles
        if role.id in framework.descendants(role_id)
    ]
    dispatch = DISPATCH_SECTION.format(title=title, subordinates="、".join(team)) if team else ""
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
        dispatch=dispatch,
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


def _dialog_tools(tasks: Any, role_id: str) -> list[BaseTool]:
    """角色对话的任务工具：看自己/子树任务、改任务要求；tasks 为空时不挂。"""

    @tool("list_my_tasks")
    def list_my_tasks() -> list[dict[str, Any]]:
        """列出你和你下属的任务（标题、状态、执行时机、验收标准、派活说明、结果摘要）。"""
        if tasks is None:
            return []
        return tasks.list_for_role(role_id)

    @tool("revise_task")
    def revise_task(
        task_id: str,
        reason: str,
        acceptance_criteria: str | None = None,
        dispatch_text: str | None = None,
        immediate: bool = False,
    ) -> dict[str, Any]:
        """改一条任务的要求；人和上级（含总指挥）都能改，运行中也能改，下一轮生效。

        Args:
            task_id: 要改的任务 id，先用 list_my_tasks 找到
            reason: 为什么改，必填，留审计痕迹
            acceptance_criteria: 新的验收标准，不填就不改
            dispatch_text: 新的派活说明，不填就不改
            immediate: 是否调成立即执行（插到该角色队首、不打断正在跑的）
        """
        if tasks is None:
            return {"error": "框架尚未建立，没有任务可改"}
        if not str(reason or "").strip():
            return {"error": "必须写明 reason：为什么改这条任务"}
        try:
            return tasks.revise(
                task_id=task_id,
                actor_type="role",
                actor_id=role_id,
                acceptance_criteria=acceptance_criteria,
                dispatch_text=dispatch_text,
                immediate=immediate,
                reason=str(reason).strip(),
            )
        except Exception as exc:  # noqa: BLE001 - 编排层错误原样回给模型，让它改参数
            return {"error": str(exc)}

    return [list_my_tasks, revise_task]


def run_dialog(
    model: ResolvedModel | BaseChatModel,
    *,
    project_dir: Path,
    role_id: str,
    messages: Sequence[BaseMessage],
    directive: str = "",
    tasks: Any | None = None,
    tags: UsageTags | None = None,
    on_event: EventSink | None = None,
) -> str:
    """跑一轮角色对话：只读人格 + 任务查看/改要求工具；按总指挥指示组织回答。"""
    from app.runtime.agent import run

    result = run(
        model,
        project_dir=project_dir,
        system_prompt=build_dialog_prompt(
            project_dir=project_dir, role_id=role_id, directive=directive
        ),
        messages=messages,
        tools=_dialog_tools(tasks, role_id),
        tags=tags,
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
