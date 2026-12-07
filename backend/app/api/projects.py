"""项目路由：列表、新建、接入、重新定位与框架状态。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import get_projects
from app.domain.project_service import ProjectService, ProjectView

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
def list_projects(projects: ProjectService = Depends(get_projects)) -> dict:
    return {"projects": [vars(view) for view in projects.list()]}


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
