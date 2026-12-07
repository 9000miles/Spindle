"""组织与角色只读接口：组织树、角色详情。

组织改动一律回对话走提案，这里只读。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import get_projects
from app.bootstrap.schema import (
    FRAMEWORK_VALID,
    MEMORY_FILE,
    Framework,
    FrameworkError,
    check_framework,
    load_framework,
)
from app.domain.project_service import ProjectService

router = APIRouter(prefix="/api/projects/{project_id}", tags=["organization"])


@router.get("/organization")
def get_organization(
    project_id: str, projects: ProjectService = Depends(get_projects)
) -> dict:
    """返回树形组织；框架未建立时返回空树与状态，前端据此引导去对话。"""
    project_dir = projects.resolve_dir(project_id)
    status, errors = check_framework(project_dir)
    if status != FRAMEWORK_VALID:
        return {"status": status, "errors": errors, "root": None, "roles": []}

    framework = load_framework(project_dir)
    return {
        "status": status,
        "errors": [],
        "root": framework.root,
        "roles": [_role_node(framework, role) for role in framework.roles],
    }


@router.get("/roles/{role_id}")
def get_role(
    project_id: str, role_id: str, projects: ProjectService = Depends(get_projects)
) -> dict:
    """角色详情：定义、汇报关系与记忆片段；记忆缺失时返回空串。"""
    project_dir = projects.resolve_dir(project_id)
    try:
        framework = load_framework(project_dir)
    except FrameworkError as exc:
        return {"status": "invalid", "errors": exc.errors}

    role = framework.role(role_id)
    if role is None:
        return {"status": "missing", "errors": [f"角色 {role_id} 不在组织树里"]}

    return {
        "status": "valid",
        "errors": [],
        "id": role.id,
        "title": role.title,
        "reports_to": role.reports_to,
        "subordinates": [r.id for r in framework.roles if r.reports_to == role.id],
        "definition": role.definition,
        "memory": _memory(project_dir, role.id),
    }


def _role_node(framework: Framework, role: Any) -> dict:
    """组织树节点：带上级、下属与定义摘要，前端不用再取一遍。"""
    definition = role.definition
    return {
        "id": role.id,
        "title": role.title,
        "reports_to": role.reports_to,
        "subordinates": [r.id for r in framework.roles if r.reports_to == role.id],
        "type": definition.get("type"),
        "mission": definition.get("mission"),
        "boundaries": definition.get("boundaries") or {},
    }


def _memory(project_dir: Path, role_id: str) -> str:
    """记忆文件由角色自己维护；这里只读，缺失时按空处理。"""
    path = project_dir / ".spindle" / "roles" / role_id / MEMORY_FILE
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


__all__ = ["router"]
