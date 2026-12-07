"""任务接口：列表、详情、手动触发排队任务。

建任务与派活在对话里由总指挥完成（见 TaskPort），这里只补人直接操作的入口。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_projects, get_settings
from app.api.task_runtime import dispatcher_for
from app.core.config import Settings
from app.domain.project_service import ProjectService
from app.scheduler.dispatcher import DispatcherError
from app.storage.tasks import TaskStore

router = APIRouter(tags=["tasks"])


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


__all__ = ["router"]
