"""工具登记处：所有内置与 Spindle 专有工具的声明式元数据（ToolSpec）。

这是旁路元数据，不参与也不改变任何工具的执行——执行路径仍留在各自的 runtime
模块里。这里只回答四个问题：有哪些工具、各自干什么、要什么参数、能碰哪些路径、
风险多高。供上层按角色裁剪、挂 Skill/MCP、生成工具清单 API 时查询。

放在领域核心层：纯数据、零框架依赖。字段以 M3 规划 02 文档 2.3 节为准。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

RiskTier = Literal["read", "controlled_write", "execute", "privileged"]
ALLOWED_RISK_TIERS: tuple[str, ...] = ("read", "controlled_write", "execute", "privileged")

# 写工具的真实写边界由角色 boundaries.write 在运行时注入；这个哨兵表示
# 「路径引用角色写边界」，避免静态登记表里写死某个具体目录。
ROLE_BOUNDARY = "<role.boundaries.write>"


@dataclass(frozen=True)
class PathScope:
    """允许的路径模式（相对项目根的 glob）；与文件路径无关的工具用 None。"""

    patterns: tuple[str, ...]


@dataclass(frozen=True)
class ToolSpec:
    """一个工具的声明式说明；字段与 M3 规划 02 文档 2.3 节一致。"""

    name: str
    description: str
    input_schema: dict[str, Any]
    risk_tier: RiskTier
    capability: str
    path_scope: PathScope | None = None


# --- input_schema 构造辅助：只为少写重复的 JSON Schema 样板，不改变语义 ---


def _obj(props: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(required)}


def _s(desc: str = "") -> dict[str, Any]:
    return {"type": "string", "description": desc} if desc else {"type": "string"}


def _int(desc: str = "") -> dict[str, Any]:
    return {"type": "integer", "description": desc} if desc else {"type": "integer"}


def _bool(desc: str = "") -> dict[str, Any]:
    return {"type": "boolean", "description": desc} if desc else {"type": "boolean"}


def _arr(items: dict[str, Any] | None = None, desc: str = "") -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "array"}
    if items is not None:
        schema["items"] = items
    if desc:
        schema["description"] = desc
    return schema


# --- 内置工具清单：框架自带的文件工具 + Spindle 自定义工具 ---

_BUILTIN_SPECS: tuple[ToolSpec, ...] = (
    # 以下 6 个由 deepagents 的 FilesystemMiddleware 提供，参数照其内部 schema 抄写
    ToolSpec(
        name="read_file",
        description="读取项目内一个文件的内容，支持按行分页。",
        input_schema=_obj(
            {
                "file_path": _s("项目内的绝对路径（虚拟根 /）"),
                "offset": _int("起始行，0 起"),
                "limit": _int("最多读多少行"),
            },
            ("file_path",),
        ),
        risk_tier="read",
        capability="filesystem.read",
        path_scope=PathScope(("/**",)),
    ),
    ToolSpec(
        name="ls",
        description="列出项目内一个目录下的条目。",
        input_schema=_obj({"path": _s("要列出的目录绝对路径")}, ("path",)),
        risk_tier="read",
        capability="filesystem.search",
        path_scope=PathScope(("/**",)),
    ),
    ToolSpec(
        name="glob",
        description="按 glob 模式查找项目内的文件。",
        input_schema=_obj(
            {
                "pattern": _s("glob 模式，如 **/*.py"),
                "path": _s("搜索起始目录，缺省为项目根"),
            },
            ("pattern",),
        ),
        risk_tier="read",
        capability="filesystem.search",
        path_scope=PathScope(("/**",)),
    ),
    ToolSpec(
        name="grep",
        description="在项目内按文本模式搜索文件内容。",
        input_schema=_obj(
            {
                "pattern": _s("要搜索的字面文本"),
                "path": _s("搜索目录，缺省为项目根"),
                "glob": _s("只搜符合该 glob 的文件"),
                "output_mode": _s("files_with_matches / content / count"),
            },
            ("pattern",),
        ),
        risk_tier="read",
        capability="filesystem.search",
        path_scope=PathScope(("/**",)),
    ),
    ToolSpec(
        name="write_file",
        description="新建或覆盖项目内一个文件；写哪里由角色写边界决定。",
        input_schema=_obj(
            {"file_path": _s("目标文件绝对路径"), "content": _s("要写入的完整内容")},
            ("file_path", "content"),
        ),
        risk_tier="controlled_write",
        capability="filesystem.write",
        path_scope=PathScope((ROLE_BOUNDARY,)),
    ),
    ToolSpec(
        name="edit_file",
        description="替换项目内文件的一段文本；写哪里由角色写边界决定。",
        input_schema=_obj(
            {
                "file_path": _s("目标文件绝对路径"),
                "old_string": _s("要被替换的原文"),
                "new_string": _s("替换后的新文本"),
                "replace_all": _bool("是否替换全部匹配"),
            },
            ("file_path", "old_string", "new_string"),
        ),
        risk_tier="controlled_write",
        capability="filesystem.write",
        path_scope=PathScope((ROLE_BOUNDARY,)),
    ),
    # 以下 10 个是 Spindle 自定义工具，定义在 runtime 各模块里
    ToolSpec(
        name="read_framework_schema",
        description="读取 .spindle 框架文件的格式与校验规则。",
        input_schema=_obj({}),
        risk_tier="read",
        capability="spindle.read",
    ),
    ToolSpec(
        name="list_roles",
        description="列出当前组织的角色 id 与名称，派活前先确认角色存在。",
        input_schema=_obj({}),
        risk_tier="read",
        capability="spindle.read",
    ),
    ToolSpec(
        name="list_tasks",
        description="查看当前项目的任务列表；带 state 可只看某一状态。",
        input_schema=_obj({"state": _s("按任务状态过滤，不填看全部")}),
        risk_tier="read",
        capability="spindle.read",
    ),
    ToolSpec(
        name="list_my_team",
        description="列出当前角色能派活的下属角色（直属与隔级）。",
        input_schema=_obj({}),
        risk_tier="read",
        capability="spindle.read",
    ),
    ToolSpec(
        name="list_my_tasks",
        description="列出当前角色及其下属的任务清单。",
        input_schema=_obj({}),
        risk_tier="read",
        capability="spindle.read",
    ),
    ToolSpec(
        name="propose_change",
        description="提交框架变更提案，人确认后由系统写入磁盘，不直写框架文件。",
        input_schema=_obj(
            {
                "type": _s("framework_create / framework_repair / role_create / role_update / organization_update"),
                "reason": _s("提案理由，给人看"),
                "files": _arr(_obj({"path": _s("文件路径"), "content": _s("文件内容")}), "要写入的文件列表"),
            },
            ("type", "reason", "files"),
        ),
        risk_tier="privileged",
        capability="spindle.propose_change",
    ),
    ToolSpec(
        name="create_task",
        description="建一条任务并指派；总指挥可指定检查角色，角色只能派给自己树下的人。",
        input_schema=_obj(
            {
                "title": _s("任务标题"),
                "acceptance_criteria": _s("验收标准，指派后冻结"),
                "assignee_role_id": _s("执行角色 id"),
                "reviewer_role_id": _s("检查角色 id（总指挥版可指定）"),
                "dispatch_mode": _s("now / queued / piggyback / remember"),
                "dispatch_text": _s("给人看的派活说明"),
                "depends_on": _arr(_s("前置任务 id"), "前置任务列表"),
            },
            ("title", "acceptance_criteria", "assignee_role_id"),
        ),
        risk_tier="controlled_write",
        capability="spindle.task",
    ),
    ToolSpec(
        name="revise_task",
        description="修改一条任务的要求（验收标准、派活说明、是否立即执行），需写明原因。",
        input_schema=_obj(
            {
                "task_id": _s("要改的任务 id"),
                "reason": _s("为什么改，留审计痕迹"),
                "acceptance_criteria": _s("新的验收标准"),
                "dispatch_text": _s("新的派活说明"),
                "immediate": _bool("是否调成立即执行"),
            },
            ("task_id", "reason"),
        ),
        risk_tier="controlled_write",
        capability="spindle.task",
    ),
    ToolSpec(
        name="submit_result",
        description="提交任务结果（摘要、产物清单、经验候选）；经验只是候选，不能直接写记忆。",
        input_schema=_obj(
            {
                "summary": _s("做了什么、改了哪些文件、还有什么没做"),
                "artifacts": _arr(_s("产物路径")),
                "lessons": _arr(_s("经验候选")),
            },
            ("summary",),
        ),
        risk_tier="controlled_write",
        capability="spindle.submit_report",
    ),
    ToolSpec(
        name="submit_review",
        description="提交检查结论（是否达标、结论、不达标项），由编排层写入。",
        input_schema=_obj(
            {
                "passed": _bool("是否达标"),
                "summary": _s("检查结论"),
                "issues": _arr(_s("不达标项")),
                "checked_artifacts": _arr(_s("实际核对过的产物路径")),
            },
            ("passed", "summary"),
        ),
        risk_tier="controlled_write",
        capability="spindle.submit_report",
    ),
)


# --- 注册表查询 API ---

_REGISTRY: dict[str, ToolSpec] = {}


def register(spec: ToolSpec) -> None:
    """登记一个工具；同名重复登记直接报错，避免静默覆盖破坏单一真相源。"""
    if spec.name in _REGISTRY:
        raise ValueError(f"工具重复登记：{spec.name}")
    _REGISTRY[spec.name] = spec


def get_tool(name: str) -> ToolSpec | None:
    """按工具名取声明；未登记返回 None，供调用方按角色裁剪时判断。"""
    return _REGISTRY.get(name)


def list_tools(
    *, capability: str | None = None, risk_tier: RiskTier | None = None
) -> tuple[ToolSpec, ...]:
    """列出工具，可按 capability（标签）和/或 risk_tier 过滤；顺序稳定。"""
    specs = tuple(_REGISTRY.values())
    if capability is not None:
        specs = tuple(spec for spec in specs if spec.capability == capability)
    if risk_tier is not None:
        specs = tuple(spec for spec in specs if spec.risk_tier == risk_tier)
    return specs


# 模块加载时把内置清单登记进去；不改任何 runtime 执行代码。
for _spec in _BUILTIN_SPECS:
    register(_spec)


__all__ = [
    "ALLOWED_RISK_TIERS",
    "ROLE_BOUNDARY",
    "PathScope",
    "ToolSpec",
    "get_tool",
    "list_tools",
    "register",
]
