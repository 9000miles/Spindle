"""内置总指挥的 bootstrap 运行：只读扫描 + 提交提案。

组织设计完全由模型给出，这里只有工具与提示词骨架，不含任何组织模板。
提案通过注入的回调落到编排层，运行时本身不碰磁盘。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.models.config import ResolvedModel
from app.runtime import loop

SCAN_LIMIT = 300
TEXT_LIMIT = 4000
INTERESTING = ("AGENTS.md", "pyproject.toml", "package.json", "Cargo.toml", "go.mod")
SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
    ".spindle", ".pytest_cache", ".idea", ".vscode",
}

SYSTEM_PROMPT = """你是这个项目的总指挥（项目级主控 Agent）。现在项目还没有角色框架，你要为它设计一套。

你可以做三件事：
1. 用 scan_project 查看项目里真实有什么（目录、关键文件内容）。
2. 用 read_framework_schema 查看框架文件的格式与校验规则。
3. 用 propose_change 提交框架提案，人确认后才会真正写入磁盘。

要求：
- 先扫描再设计，不要凭空假设项目内容。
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
    model: ResolvedModel,
    project_dir: Path,
    *,
    project_name: str,
    propose: Callable[[str, list[dict[str, str]], str], str],
) -> BootstrapResult:
    """跑一轮 bootstrap；propose(type, files, reason) 返回提案 id。"""
    created: dict[str, str] = {}

    def handle_propose(args: dict[str, Any]) -> dict[str, Any]:
        files = args.get("files")
        reason = str(args.get("reason") or "").strip()
        if not isinstance(files, list) or not files:
            return {"error": "files 必须是非空数组"}
        if not reason:
            return {"error": "必须写明提案理由"}
        proposal_id = propose(str(args.get("type") or "framework_create"), files, reason)
        created["id"] = proposal_id
        return {"proposal_id": proposal_id, "status": "pending", "note": "提案已入库，等人确认"}

    handlers = {
        "scan_project": lambda args: _scan(project_dir, args),
        "read_framework_schema": lambda args: _schema(),
        "propose_change": handle_propose,
    }

    result = loop.run(
        model,
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"项目名：{project_name}\n项目目录：{project_dir}\n请先扫描项目，再设计角色框架并提交提案。",
            },
        ],
        tools=_TOOLS,
        handlers=handlers,
        stop_when=lambda state: "id" in created,
    )
    return BootstrapResult(
        text=result.final_text,
        proposal_id=created.get("id"),
        events=result.events,
        steps=len(result.events),
    )


def _scan(project_dir: Path, args: dict[str, Any]) -> dict[str, Any]:
    """只读扫描：目录树 + 关键文件开头。深度与条数都有上限，避免大仓库拖垮一轮。"""
    depth = min(int(args.get("depth") or 2), 4)
    entries: list[str] = []
    for path in sorted(project_dir.rglob("*")):
        relative = path.relative_to(project_dir)
        if any(part in SKIP_DIRS for part in relative.parts):
            continue
        if len(relative.parts) > depth:
            continue
        suffix = "/" if path.is_dir() else ""
        entries.append(f"{relative.as_posix()}{suffix}")
        if len(entries) >= SCAN_LIMIT:
            entries.append("...(已截断)")
            break

    files: dict[str, str] = {}
    for target in sorted(project_dir.iterdir()):
        if not target.is_file():
            continue
        # README 的扩展名不固定（.md/.txt/无），按前缀匹配，其余按完整文件名
        if target.name in INTERESTING or target.name.startswith("README"):
            files[target.name] = _read_head(target)

    return {"tree": entries, "files": files, "truncated": len(entries) >= SCAN_LIMIT}


def _read_head(path: Path, limit: int = TEXT_LIMIT) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"读取失败：{exc}"
    return text[:limit] + ("\n...(已截断)" if len(text) > limit else "")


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


_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "scan_project",
            "description": "只读扫描项目目录结构与关键文件（README、AGENTS.md、构建配置）。",
            "parameters": {
                "type": "object",
                "properties": {"depth": {"type": "integer", "description": "扫描深度，默认 2，最大 4"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_framework_schema",
            "description": "读取 .spindle 框架文件的格式与校验规则。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_change",
            "description": "提交框架变更提案，人确认后由系统写入磁盘。",
            "parameters": {
                "type": "object",
                "properties": {
                    "type": {
                        "type": "string",
                        "enum": ["framework_create", "framework_repair"],
                        "description": "首次创建用 framework_create，修复已有框架用 framework_repair",
                    },
                    "reason": {"type": "string", "description": "为什么这样设计，给人看"},
                    "files": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "path": {"type": "string"},
                                "content": {"type": "string"},
                            },
                            "required": ["path", "content"],
                        },
                    },
                },
                "required": ["type", "reason", "files"],
            },
        },
    },
]


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


__all__ = ["BootstrapResult", "run_bootstrap"]