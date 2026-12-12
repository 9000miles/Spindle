"""任务接口：列表、详情、手动触发排队任务。

建任务与派活在对话里由总指挥完成（见 TaskPort），这里只补人直接操作的入口。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.chat import notify_task_cancelled
from app.api.deps import get_projects, get_settings
from app.api.task_runtime import dispatcher_for, lesson_for, review_for, supervision_for
from app.core.config import Settings
from app.domain.project_service import ProjectService
from app.domain.task import TaskError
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


def _task_payload(task) -> dict:
    """任务对外的统一形状；列表与详情共用，避免两处字段各写一遍漏掉新字段。"""
    return {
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
        "depends_on": list(task.depends_on),
        "dispatched_by": task.dispatched_by,
        "attempt": task.attempt,
        "created_at": task.created_at,
        "updated_at": task.updated_at,
    }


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
    return {"tasks": [_task_payload(item) for item in items]}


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
    return {"task": _task_payload(task)}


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


@router.post("/api/projects/{project_id}/tasks/{task_id}/cancel")
def cancel_task(
    project_id: str,
    task_id: str,
    reason: str = "",
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """人取消任务：改状态、释放锁，并通知派单人重新规划。"""
    projects.get(project_id)
    dispatcher = dispatcher_for(project_id, settings=settings, projects=projects)
    try:
        task = dispatcher.cancel(task_id, reason=reason)
    except (DispatcherError, TaskError) as exc:
        return {"error": str(exc)}
    # 通知派单人在后台跑一轮；它正忙就只落消息，不影响取消结果
    try:
        notify_task_cancelled(project_id, task=task, reason=reason)
    except Exception:  # noqa: BLE001 - 通知失败不能回滚已完成的取消
        pass
    return {"task_id": task_id, "state": task.state}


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
    except Exception:
        # 模型超时/不可用会抛 httpx/openai 的异常，不是 RuntimeError；这里给人话而非裸 500。
        return {"error": "生成复盘草案失败：模型暂时不可用或响应超时，请稍后重试"}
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
