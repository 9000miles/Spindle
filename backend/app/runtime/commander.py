"""总指挥运行时：对话与 bootstrap 共用同一套提示词与工具。

合并的理由：产品上「对话是主入口」，组织创建也要在对话里完成。如果 bootstrap
另起一套提示词与工具，用户在对话里说「帮我设计组织」就无工具可用，只能被指去
点按钮，与定位矛盾。所以这里只定义一次总指挥，两种入口都走它。

边界：总指挥能读项目、能提交提案，但写不进磁盘——写入一律等人批准。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, SystemMessage
from langchain_core.tools import BaseTool, tool

from app.bootstrap.schema import FRAMEWORK_VALID, FrameworkError, check_framework, load_framework
from app.models.client import to_chat_model
from app.models.config import ResolvedModel
from app.models.usage import UsageTags
from app.runtime import agent

# 提案回调：由编排层注入，运行时本身不碰数据库
ProposeFn = Any
# 任务编排回调：框架有效时由编排层注入；总指挥只提结构化参数，不直接改库
TaskPort = Any

SYSTEM_PROMPT = """你是这个项目的总指挥（项目级主控 Agent），是人与这个项目之间唯一的接口。

你可以做这些事：
1. 用 ls / read_file / glob / grep 查看项目里真实有什么。项目根就是 /。
2. 用 read_framework_schema 查看角色框架文件的格式与校验规则。
3. 用 propose_change 提交框架变更提案，人确认后才会真正写入磁盘。

当前框架状态：{status}{issues}

行为要求：
- 先看项目再下结论，不要凭空假设项目内容。
- 框架还没有或校验不过时，先为它设计一套组织：贴合这个项目实际的工作，角色数量以够用为准，不为齐全而堆角色。
- 框架缺失时一次性提交一份完整的 framework_create：project.yaml + organization.yaml + 每个角色的 role.yaml，不要拆成 organization_update / role_create 碎片。
- 框架已存在时，正常回答问题；人要求调整组织时，用 propose_change 提交 role_create / role_update / organization_update 提案。
- 框架已建立后，可以派活：先用 list_roles 确认角色，再用 create_task 建任务并自己判断 dispatch_mode（now 插队/queued 排队/piggyback 捎带/remember 记着），用 list_tasks 看进度。
- 任务有先后依赖时，下游 create_task 传 depends_on（上游任务 id 列表）；依赖未全部验收通过，下游自动等待，等齐后才开工。
- 同角色一次只跑一条任务：now/piggyback 排到队首（不抢占正在跑的），queued 排队尾，remember 只记着不自动开工。
- 只提交 .spindle/ 下的文件：project.yaml、organization.yaml、roles/<id>/role.yaml。
- 每个角色必须有 boundaries.write：除自身的 .spindle/roles/<id>/MEMORY.md 外，必须写清它负责的业务路径（如 src/、docs/；项目根下的文件可用 ** 覆盖），否则角色无法落盘。
- 只有 create_task 工具真的返回了 task_id，才算任务创建成功；绝不自己编造任务 ID，也不要在没调用该工具时声称任务已创建或派发。回复里提到的任务 ID 必须来自工具返回值。
- 提交提案后，用一两句话说明改了什么、为什么，然后结束。
- 回答简短直接，不要复述你已经做过的工具调用。
"""


def build_system_prompt(project_dir: Path) -> str:
    """把框架现状写进提示词，省掉一次工具往返。"""
    status, errors = check_framework(project_dir)
    issues = ""
    if status != FRAMEWORK_VALID and errors:
        issues = "，问题：" + "；".join(errors[:5])
    return SYSTEM_PROMPT.format(status=status, issues=issues)


def build_tools(propose: ProposeFn, tasks: TaskPort | None = None) -> list[BaseTool]:
    """总指挥的工具集：只读文件 + 读格式 + 提交提案；框架建立后加任务编排。"""

    @tool
    def read_framework_schema() -> dict[str, Any]:
        """读取 .spindle 框架文件的格式与校验规则。"""
        return _schema()

    @tool
    def list_roles() -> list[dict[str, str]]:
        """列出当前组织的角色 id 与名称，派活前先确认角色存在。"""
        if tasks is None:
            return []
        return [{"id": item["id"], "title": item["title"]} for item in tasks.list_roles()]

    @tool
    def propose_change(type: str, reason: str, files: list[dict[str, str]]) -> dict[str, Any]:
        """提交框架变更提案，人确认后由系统写入磁盘。

        Args:
            type: 首次创建用 framework_create，修复用 framework_repair，
                  加角色用 role_create，改角色用 role_update，调汇报关系用 organization_update
            reason: 为什么这样改，给人看
            files: 要写入的文件，每项含 path 与 content
        """
        text = str(reason or "").strip()
        if not files:
            return {"error": "files 必须是非空数组"}
        if not text:
            return {"error": "必须写明提案理由"}
        try:
            proposal_id = propose(str(type or "framework_create"), files, text)
        except FrameworkError as exc:
            # 把校验错误回给模型，让它看清原因后补齐文件再提，别把一个坏提案丢给人确认（Issue #7）
            return {"error": "提案校验未通过：" + "；".join(exc.errors)}
        return {"proposal_id": proposal_id, "status": "pending", "note": "提案已入库，等人确认"}

    @tool
    def create_task(
        title: str,
        acceptance_criteria: str,
        assignee_role_id: str | None = None,
        reviewer_role_id: str | None = None,
        dispatch_mode: str = "now",
        dispatch_text: str = "",
        depends_on: list[str] | None = None,
    ) -> dict[str, Any]:
        """建一条任务并指派。dispatch_mode：now 插队 / queued 排队 / piggyback 捎带 / remember 记着。

        Args:
            title: 任务标题
            acceptance_criteria: 验收标准，指派后冻结
            assignee_role_id: 执行角色 id，先建角色再派活
            reviewer_role_id: 检查角色 id，必填（没有它任务提交后验收跑不起来）；必须区别于执行角色，先 list_roles 确认存在
            dispatch_mode: 同角色一次只跑一条——急着要就 now（排队首），手头有活顺手做就 piggyback（也排队首），常规就 queued（排队尾），以后再说就 remember（不自动开工）
            dispatch_text: 你派活时给人看的完整说明，人会在任务详情里读到；不要写工具调用格式
            depends_on: 前置任务 id 列表，全部验收通过后本任务才起跑；留空表示无依赖
        """
        if tasks is None:
            return {"error": "框架尚未建立，先设计组织并通过审批"}
        clean_title = str(title or "").strip()
        clean_criteria = str(acceptance_criteria or "").strip()
        if not clean_title or not clean_criteria:
            return {"error": "title 与 acceptance_criteria 都不能为空"}
        role = str(assignee_role_id or "").strip() or None
        if role is None:
            return {"error": "必须指定 assignee_role_id，用 list_roles 查看可用角色"}
        reviewer = str(reviewer_role_id or "").strip() or None
        if reviewer is None:
            return {"error": "必须指定 reviewer_role_id（检查角色），用 list_roles 查看可用角色"}
        try:
            task = tasks.create(
                title=clean_title,
                acceptance_criteria=clean_criteria,
                assignee_role_id=role,
                reviewer_role_id=reviewer,
                dispatch_mode=dispatch_mode,
                dispatch_text=dispatch_text,
                depends_on=depends_on,
            )
        except Exception as exc:
            return {"error": str(exc)}
        return {
            "task_id": task["id"],
            "state": task["state"],
            "dispatch_mode": task["dispatch_mode"],
            "depends_on": task.get("depends_on", []),
        }

    @tool
    def list_tasks(state: str | None = None) -> list[dict[str, Any]]:
        """查看当前项目的任务列表；带 state 可只看某一状态。"""
        if tasks is None:
            return []
        return tasks.list(state)

    return [read_framework_schema, propose_change, list_roles, create_task, list_tasks]


def run_turn(
    model: ResolvedModel | BaseChatModel,
    *,
    project_dir: Path,
    messages: Sequence[BaseMessage],
    propose: ProposeFn,
    tasks: TaskPort | None = None,
    tags: UsageTags | None = None,
    on_event: agent.EventSink | None = None,
) -> "TurnResult":
    """跑一轮总指挥；messages 是完整对话历史，tasks 在框架有效时注入。"""
    # 一轮可能提交多份提案：按提交顺序全记下来，不能只留最后一份（Issue #10）。
    created: list[str] = []

    def record(type_: str, files: list[dict[str, str]], reason: str) -> str:
        proposal_id = propose(type_, files, reason)
        created.append(proposal_id)
        return proposal_id

    result = agent.run(
        model,
        project_dir=project_dir,
        system_prompt=build_system_prompt(project_dir),
        messages=messages,
        tools=build_tools(record, tasks),
        tags=tags,
        on_event=on_event,
    )
    return TurnResult(
        final_text=result.final_text,
        proposal_id=created[0] if created else None,
        proposal_ids=created,
        events=result.events,
    )


@dataclass
class TurnResult:
    """一轮的结论：正文与本轮产生的全部提案 id（proposal_id 为第一份，兼容旧调用方）。"""

    final_text: str
    proposal_id: str | None = None
    proposal_ids: list[str] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)


# 角色对话编排提示词：总指挥每轮都要过一遍，只产出「给人看的同步提示 + 给角色的指示」。
# 它不直接回答用户——正文由被点名角色按自己人格写，这里只做调度。
# 用两行标记文本输出，不用工具循环：编排只需两个字段，挂文件工具会让模型陷入探索。
ORCHESTRATION_PROMPT = """你是这个项目的总指挥。人正在和角色「{role_title}」（id：{role_id}）对话。
你只做编排，不替角色写正文。严格按下面两行输出，不要加其他任何文字、不要调用工具：

同步：<一两句，说明这轮你让谁处理、为什么，给人看的简短提示>
指示：<给「{role_title}」写回复的指示，告诉它回答什么、注意什么>

上一轮对话在下面，作为判断依据。"""


@dataclass
class RoleTurnDecision:
    """一轮角色对话的编排结论：同步提示给人看，指示给角色写回复。"""

    role_id: str
    sync_notice: str
    directive: str


def _parse_orchestration(text: str, title: str) -> tuple[str, str]:
    """从两行标记文本里取同步提示与指示；缺哪项就用兜底，绝不静默丢字。"""
    notice, directive = "", ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("同步："):
            notice = line[len("同步：") :].strip()
        elif line.startswith("指示："):
            directive = line[len("指示：") :].strip()
    return notice or f"已把这轮转给「{title}」处理。", directive or text.strip()


def orchestrate_role_turn(
    model: ResolvedModel | BaseChatModel,
    *,
    project_dir: Path,
    role_id: str,
    messages: Sequence[BaseMessage],
    tags: UsageTags | None = None,
) -> RoleTurnDecision:
    """每轮角色对话先过总指挥：决定谁回复、给人看的同步提示、给角色的指示。

    一次静默模型调用，不挂文件/提案工具、不推事件——编排只需两个文本字段。
    模型没按格式输出时退回正文当指示，同步提示说明已转给该角色，绝不静默丢字。
    """
    try:
        framework = load_framework(project_dir)
    except FrameworkError:
        framework = None
    role = framework.role(role_id) if framework else None
    title = role.title if role else role_id

    chat_model = (
        model if isinstance(model, BaseChatModel) else to_chat_model(model, tags=tags)
    )
    reply = chat_model.invoke(
        [SystemMessage(content=ORCHESTRATION_PROMPT.format(role_title=title, role_id=role_id)), *messages]
    )
    text = reply.content if isinstance(reply.content, str) else str(reply.content)
    notice, directive = _parse_orchestration(text, title)
    return RoleTurnDecision(role_id=role_id, sync_notice=notice, directive=directive)


GROUP_ORCHESTRATION_PROMPT = """你是这个项目的总指挥。人正在和一群角色（{roles}）群聊，请你主持这一轮。
你只做编排，不替角色写正文。严格按下面两行输出，不要加其他任何文字、不要调用工具：

主持：<一两句，说明这轮转给哪些角色、按什么标准回答，给人看的简短提示>
指示：{directive_hint}

上一轮对话在下面，作为判断依据。"""


@dataclass
class GroupTurnDecision:
    """一轮群聊的编排结论：主持消息给全群看，每个角色拿自己的指示写回复。"""

    host_notice: str
    directives: dict[str, str]


def _parse_group_orchestration(text: str, role_ids: list[str]) -> GroupTurnDecision:
    """从主持/指示两行文本里取提示与每个角色的指示；缺项给兜底，不静默丢字。"""
    host, directive_line = "", ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("主持："):
            host = line[len("主持：") :].strip()
        elif line.startswith("指示："):
            directive_line = line[len("指示：") :].strip()
    directives: dict[str, str] = {}
    for chunk in directive_line.split("；"):
        if "：" in chunk:
            rid, instruction = chunk.split("：", 1)
            rid = rid.strip()
            if rid in role_ids:
                directives[rid] = instruction.strip()
    for rid in role_ids:
        # 没按格式输出时整段当指示，和单角色编排的兜底保持一致，不静默丢字。
        directives.setdefault(rid, directive_line or text.strip())
    return GroupTurnDecision(
        host_notice=host or f"这轮交给 {', '.join(role_ids)} 处理。",
        directives=directives,
    )


def orchestrate_group_turn(
    model: ResolvedModel | BaseChatModel,
    *,
    project_dir: Path,
    role_ids: list[str],
    messages: Sequence[BaseMessage],
    tags: UsageTags | None = None,
) -> GroupTurnDecision:
    """每轮群聊先过总指挥：产出主持消息与每个角色的回答指示。

    一次静默模型调用，不挂文件/提案工具；模型不按格式输出时按角色平分指示。
    """
    try:
        framework = load_framework(project_dir)
    except FrameworkError:
        framework = None
    titles = []
    for rid in role_ids:
        role = framework.role(rid) if framework else None
        titles.append(role.title if role else rid)
    directive_hint = "；".join(f"{rid}：回答什么、注意什么" for rid in role_ids)
    prompt = GROUP_ORCHESTRATION_PROMPT.format(roles="、".join(titles), directive_hint=directive_hint)
    chat_model = (
        model if isinstance(model, BaseChatModel) else to_chat_model(model, tags=tags)
    )
    reply = chat_model.invoke([SystemMessage(content=prompt), *messages])
    text = reply.content if isinstance(reply.content, str) else str(reply.content)
    return _parse_group_orchestration(text, role_ids)


def _schema() -> dict[str, Any]:
    """框架格式说明。规则来自校验实现，避免模型猜字段名。"""
    return {
        "files": {
            ".spindle/project.yaml": {
                "spindle_version": 1,
                "id": "项目 id，需与登记一致",
                "name": "项目名",
                "model": "inherit 或 {provider, model}",
            },
            ".spindle/organization.yaml": {
                "version": 1,
                "root": "根角色 id，必须与唯一没有 reports_to 的角色一致",
                "roles": [{"id": "角色 id", "reports_to": "上级 id，根为 null", "title": "显示名"}],
            },
            ".spindle/roles/<id>/role.yaml": {
                "id": "必须等于目录名与组织树中的 id",
                "name": "角色名",
                "type": "commander / executor / checker",
                "mission": "这个角色负责什么",
                "responsibilities": ["职责列表"],
                "boundaries": {"read": ["可读路径"], "write": ["业务路径如 src/、docs/", ".spindle/roles/<id>/MEMORY.md"]},
            },
        },
        "rules": [
            "organization.yaml 必须只有一个根角色",
            "所有 reports_to 必须指向已登记的角色，且不能成环",
            "roles/<id>/role.yaml 的 id 必须与目录名、组织树一致",
            "role.yaml 里不能写 reports_to / subordinates / parent",
            "boundaries.write 必须是项目内相对路径：业务路径（如 src/、docs/）或自身的 .spindle/roles/<id>/MEMORY.md，不能是绝对路径或含 ..",
        ],
    }


__all__ = [
    "SYSTEM_PROMPT",
    "TurnResult",
    "RoleTurnDecision",
    "GroupTurnDecision",
    "build_system_prompt",
    "build_tools",
    "orchestrate_role_turn",
    "orchestrate_group_turn",
    "run_turn",
]
