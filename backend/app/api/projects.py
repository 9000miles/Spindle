"""项目路由：列表、新建、接入、重新定位与框架状态。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import get_projects, get_settings
from app.bootstrap.schema import FRAMEWORK_VALID, load_framework
from app.core.config import Settings
from app.domain.project_service import ProjectService, ProjectView
from app.storage.events import EventStore
from app.storage.tasks import TaskStore

router = APIRouter(prefix="/api/projects", tags=["projects"])


class CreateProjectBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    id: str | None = Field(default=None, description="可选的项目 ID，缺省由名称推导")


class AttachProjectBody(BaseModel):
    path: str = Field(min_length=1)
    name: str | None = Field(default=None, max_length=120)


class RelocateBody(BaseModel):
    path: str = Field(min_length=1)


@router.get("")
def list_projects(
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """项目列表；卡片需要的角色数/任务数/最近活动在这里聚合，前端不自行拼。"""
    tasks = TaskStore(settings.state_db)
    events = EventStore(settings.state_db)
    items: list[dict] = []
    for view in projects.list():
        row = vars(view)
        row["role_count"] = _role_count(view)
        row["task_count"] = tasks.count(view.id) if view.available else 0
        row["last_activity"] = events.latest_activity(view.id)
        items.append(row)
    return {"projects": items}


def _role_count(view: ProjectView) -> int:
    """框架无效时算 0；列表不该因为某个项目损坏就整体失败。"""
    if view.framework != FRAMEWORK_VALID or not view.available:
        return 0
    from pathlib import Path

    try:
        return len(load_framework(Path(view.path)).roles)
    except Exception:
        return 0


@router.post("", status_code=201)
def create_project(
    body: CreateProjectBody, projects: ProjectService = Depends(get_projects)
) -> dict:
    view = projects.create(name=body.name, project_id=body.id)
    return vars(view)


@router.post("/attach", status_code=201)
def attach_project(
    body: AttachProjectBody, projects: ProjectService = Depends(get_projects)
) -> dict:
    return vars(projects.attach(directory=Path(body.path), name=body.name))


@router.post("/{project_id}/relocate")
def relocate_project(
    project_id: str,
    body: RelocateBody,
    projects: ProjectService = Depends(get_projects),
) -> dict:
    return vars(projects.relocate(project_id, Path(body.path)))


@router.get("/{project_id}")
def get_project(project_id: str, projects: ProjectService = Depends(get_projects)) -> dict:
    return vars(projects.get(project_id))


@router.get("/{project_id}/framework")
def get_framework(
    project_id: str, projects: ProjectService = Depends(get_projects)
) -> dict:
    """框架状态独立成接口，前端据此决定是否进入 bootstrap 引导。"""
    view: ProjectView = projects.get(project_id)
    return {"project_id": view.id, "framework": view.framework}
