"""内置总指挥的 bootstrap 运行：只读扫描 + 提交提案。

组织设计完全由模型给出，这里只有工具与提示词骨架，不含任何组织模板。
提案通过注入的回调落到编排层，运行时本身不碰磁盘。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.tools import tool

from app.models.config import ResolvedModel
from app.runtime import agent

SYSTEM_PROMPT = """你是这个项目的总指挥（项目级主控 Agent）。现在项目还没有角色框架，你要为它设计一套。

你可以做三件事：
1. 用 ls / read_file / glob / grep 查看项目里真实有什么。项目根就是 /。
2. 用 read_framework_schema 查看框架文件的格式与校验规则。
3. 用 propose_change 提交框架提案，人确认后才会真正写入磁盘。

要求：
- 先看项目再设计，不要凭空假设项目内容。
- 组织要贴合这个项目实际的工作，角色数量以够用为准，不要为了齐全而堆角色。
- 只提交 .spindle/ 下的文件：project.yaml、organization.yaml、roles/<id>/role.yaml。
- 每个角色必须有 boundaries.write，且只能写自己的 .spindle/roles/<id>/MEMORY.md。
- 提交提案后，用一两句话向人说明你设计了哪些角色、为什么这样分工，然后结束。
"""


@dataclass
class BootstrapResult:
    text: str
    proposal_id: str | None = None
    events: list[dict[str, Any]] = field(default_factory=list)
    steps: int = 0


def run_bootstrap(
    model: ResolvedModel | BaseChatModel,
    project_dir: Path,
    *,
    project_name: str,
    propose: callable,
) -> BootstrapResult:
    """跑一轮 bootstrap；propose(type, files, reason) 返回提案 id。"""
    created: dict[str, str] = {}

    @tool
    def read_framework_schema() -> dict[str, Any]:
        """读取 .spindle 框架文件的格式与校验规则。"""
        return _schema()

    @tool
    def propose_change(type: str, reason: str, files: list[dict[str, str]]) -> dict[str, Any]:
        """提交框架变更提案，人确认后由系统写入磁盘。

        Args:
            type: 首次创建用 framework_create，修复已有框架用 framework_repair
            reason: 为什么这样设计，给人看
            files: 要写入的文件，每项含 path 与 content
        """
        text = str(reason or "").strip()
        if not files:
            return {"error": "files 必须是非空数组"}
        if not text:
            return {"error": "必须写明提案理由"}
        proposal_id = propose(str(type or "framework_create"), files, text)
        created["id"] = proposal_id
        return {"proposal_id": proposal_id, "status": "pending", "note": "提案已入库，等人确认"}

    result = agent.run(
        model,
        project_dir=project_dir,
        system_prompt=SYSTEM_PROMPT,
        user_message=(
            f"项目名：{project_name}\n项目目录：{project_dir}\n"
            "请先看项目里有什么，再设计角色框架并提交提案。"
        ),
        tools=[read_framework_schema, propose_change],
    )
    return BootstrapResult(
        text=result.final_text,
        proposal_id=created.get("id"),
        events=result.events,
        steps=len(result.events),
    )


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
                "boundaries": {"read": ["可读路径"], "write": ["只能写自己的 MEMORY.md"]},
            },
        },
        "rules": [
            "organization.yaml 必须只有一个根角色",
            "所有 reports_to 必须指向已登记的角色，且不能成环",
            "roles/<id>/role.yaml 的 id 必须与目录名、组织树一致",
            "role.yaml 里不能写 reports_to / subordinates / parent",
            "boundaries.write 只能是 .spindle/roles/<id>/MEMORY.md，不能是绝对路径或含 ..",
        ],
    }


__all__ = ["BootstrapResult", "SYSTEM_PROMPT", "run_bootstrap"]
