"""任务接口：列表、详情、手动触发排队任务。

建任务与派活在对话里由总指挥完成（见 TaskPort），这里只补人直接操作的入口。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import get_projects, get_settings
from app.api.task_runtime import dispatcher_for, lesson_for, review_for, supervision_for
from app.core.config import Settings
from app.domain.project_service import ProjectService
from app.orchestrator.review import ReviewError
from app.scheduler.dispatcher import DispatcherError
from app.storage.tasks import TaskStore

router = APIRouter(tags=["tasks"])


class SupervisionConfirm(BaseModel):
    """人确认复盘的表单：四项可编辑，结论必填，决定三选一。"""

    task_definition: str = ""
    assignment: str = ""
    support: str = ""
    organization: str = ""
    conclusion: str = ""
    decision: str = "rework"


def _store(settings: Settings = Depends(get_settings)) -> TaskStore:
    return TaskStore(settings.state_db)


@router.get("/api/projects/{project_id}/tasks")
def list_tasks(
    project_id: str,
    state: str | None = None,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    projects.get(project_id)
    store = TaskStore(settings.state_db)
    items = store.list(project_id, state=state)
    return {
        "tasks": [
            {
                "id": item.id,
                "title": item.title,
                "state": item.state,
                "assignee_role_id": item.assignee_role_id,
                "reviewer_role_id": item.reviewer_role_id,
                "dispatch_mode": item.dispatch_mode,
                "acceptance_criteria": item.acceptance_criteria,
                "dispatch_text": item.dispatch_text,
                "summary": item.summary,
                "artifact_paths": list(item.artifact_paths),
                "created_at": item.created_at,
                "updated_at": item.updated_at,
            }
            for item in items
        ]
    }


@router.get("/api/projects/{project_id}/tasks/{task_id}")
def get_task(
    project_id: str,
    task_id: str,
    projects: ProjectService = Depends(get_projects),
    store: TaskStore = Depends(_store),
) -> dict:
    projects.get(project_id)
    task = store.get(project_id, task_id)
    if task is None:
        return {"error": "任务不存在"}
    return {
        "task": {
            "id": task.id,
            "title": task.title,
            "state": task.state,
            "assignee_role_id": task.assignee_role_id,
            "reviewer_role_id": task.reviewer_role_id,
            "dispatch_mode": task.dispatch_mode,
            "acceptance_criteria": task.acceptance_criteria,
            "dispatch_text": task.dispatch_text,
            "summary": task.summary,
            "artifact_paths": list(task.artifact_paths),
            "created_at": task.created_at,
            "updated_at": task.updated_at,
        }
    }


@router.post("/api/projects/{project_id}/tasks/{task_id}/start")
def start_task(
    project_id: str,
    task_id: str,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """人显式触发一个排队/捎带/阻塞的任务；只有 assigned 能起。"""
    projects.get(project_id)
    dispatcher = dispatcher_for(project_id, settings=settings, projects=projects)
    try:
        started = dispatcher.start_queued(task_id)
    except DispatcherError as exc:
        return {"error": str(exc)}
    return {"task_id": task_id, "started": started}


@router.get("/api/projects/{project_id}/tasks/{task_id}/review")
def get_review(
    project_id: str,
    task_id: str,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """人确认页：检查结论 + 任务摘要 + 产出文件清单。"""
    projects.get(project_id)
    # 服务重启后注册表为空，先确保编排初始化（与 start_task 同模式），否则 review_for 抛 500。
    dispatcher_for(project_id, settings=settings, projects=projects)
    task = TaskStore(settings.state_db).get(project_id, task_id)
    if task is None:
        return {"error": "任务不存在"}
    return {"detail": review_for(project_id).review_detail(task)}


@router.post("/api/projects/{project_id}/tasks/{task_id}/accept")
def accept_task(
    project_id: str,
    task_id: str,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """人确认通过：awaiting_human → accepted。"""
    projects.get(project_id)
    dispatcher_for(project_id, settings=settings, projects=projects)
    task = TaskStore(settings.state_db).get(project_id, task_id)
    if task is None:
        return {"error": "任务不存在"}
    try:
        moved = review_for(project_id).accept(task)
    except ReviewError as exc:
        return {"error": str(exc)}
    return {"task_id": task_id, "state": moved.state}


@router.post("/api/projects/{project_id}/tasks/{task_id}/reject")
def reject_task(
    project_id: str,
    task_id: str,
    reason: str = "",
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """人驳回：awaiting_human → supervising，先复盘不直接返工。"""
    projects.get(project_id)
    dispatcher_for(project_id, settings=settings, projects=projects)
    task = TaskStore(settings.state_db).get(project_id, task_id)
    if task is None:
        return {"error": "任务不存在"}
    try:
        moved = review_for(project_id).reject(task, reason=reason)
    except ReviewError as exc:
        return {"error": str(exc)}
    return {"task_id": task_id, "state": moved.state}


@router.get("/api/projects/{project_id}/tasks/{task_id}/supervision")
def get_supervision(
    project_id: str,
    task_id: str,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """复盘页：检查意见 + 执行摘要 + 已确认的复盘记录。"""
    projects.get(project_id)
    dispatcher_for(project_id, settings=settings, projects=projects)
    task = TaskStore(settings.state_db).get(project_id, task_id)
    if task is None:
        return {"error": "任务不存在"}
    return {"detail": supervision_for(project_id).detail(task)}


class LessonDecisionBody(BaseModel):
    """审核经验候选的表单：去向三选一，理由必填。"""

    target: str
    reason: str


@router.get("/api/projects/{project_id}/lessons")
def list_lessons(
    project_id: str,
    status: str | None = None,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """经验审核页：列出该项目全部候选及审核决定。"""
    projects.get(project_id)
    dispatcher_for(project_id, settings=settings, projects=projects)
    return {"candidates": lesson_for(project_id).list(status=status)}


@router.get("/api/projects/{project_id}/tasks/{task_id}/lessons")
def list_task_lessons(
    project_id: str,
    task_id: str,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """任务详情页：这个任务产出的经验候选及审核结果。"""
    projects.get(project_id)
    dispatcher_for(project_id, settings=settings, projects=projects)
    return {"candidates": lesson_for(project_id).list(task_id=task_id)}


@router.post("/api/projects/{project_id}/lessons/{candidate_id}/decide")
def decide_lesson(
    project_id: str,
    candidate_id: str,
    body: LessonDecisionBody,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """总指挥审核一条经验候选：写角色记忆 / 写项目教训 / 丢弃。"""
    projects.get(project_id)
    dispatcher_for(project_id, settings=settings, projects=projects)
    try:
        return lesson_for(project_id).decide(
            candidate_id, target=body.target, reason=body.reason
        )
    except RuntimeError as exc:
        return {"error": str(exc)}


@router.post("/api/projects/{project_id}/tasks/{task_id}/supervision/draft")
def draft_supervision(
    project_id: str,
    task_id: str,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """总指挥出四项复盘草案，人可编辑；不落库。"""
    projects.get(project_id)
    dispatcher_for(project_id, settings=settings, projects=projects)
    task = TaskStore(settings.state_db).get(project_id, task_id)
    if task is None:
        return {"error": "任务不存在"}
    try:
        draft = supervision_for(project_id).draft(task)
    except RuntimeError as exc:
        return {"error": str(exc)}
    return {"draft": draft}


@router.post("/api/projects/{project_id}/tasks/{task_id}/supervision/confirm")
def confirm_supervision(
    project_id: str,
    task_id: str,
    body: SupervisionConfirm,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """人确认复盘：supervising → rework/assigned/escalated，决定返工则自动重跑。"""
    projects.get(project_id)
    dispatcher_for(project_id, settings=settings, projects=projects)
    task = TaskStore(settings.state_db).get(project_id, task_id)
    if task is None:
        return {"error": "任务不存在"}
    try:
        moved = supervision_for(project_id).confirm(task, body.model_dump())
    except RuntimeError as exc:
        return {"error": str(exc)}
    return {"task_id": task_id, "state": moved.state}


__all__ = ["router"]
