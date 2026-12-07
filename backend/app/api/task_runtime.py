"""任务调度器的进程级注册表。

同一项目只应有一个 TaskDispatcher：API 手动触发与总指挥派活必须共用它，
否则两个实例各自记 running，会重复起同一个任务。
"""

from __future__ import annotations

import threading
from pathlib import Path

from app.api.chat import publish
from app.core.config import Settings
from app.domain.project_service import ProjectService
from app.scheduler.dispatcher import TaskDispatcher
from app.storage.events import EventStore
from app.storage.locks import PathLocks
from app.storage.tasks import TaskStore

_REGISTRY: dict[str, TaskDispatcher] = {}
_GUARD = threading.Lock()


def dispatcher_for(
    project_id: str,
    *,
    settings: Settings,
    projects: ProjectService,
) -> TaskDispatcher:
    """取（或建）该项目的调度器；project_dir 由项目服务保证是真实路径。"""
    with _GUARD:
        existing = _REGISTRY.get(project_id)
        if existing is not None:
            return existing
        project_dir = projects.resolve_dir(project_id)
        dispatcher = TaskDispatcher(
            tasks=TaskStore(settings.state_db),
            locks=PathLocks(settings.state_db),
            events=EventStore(settings.state_db),
            home=settings.home,
            project_id=project_id,
            project_dir=project_dir,
            publish=lambda pid, kind, run_id, payload: publish(pid, kind, run_id or "", payload),
        )
        _REGISTRY[project_id] = dispatcher
        return dispatcher


def reset() -> None:
    """仅供测试清空注册表。"""
    with _GUARD:
        _REGISTRY.clear()


__all__ = ["dispatcher_for", "reset"]
