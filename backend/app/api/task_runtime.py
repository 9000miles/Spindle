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
from app.orchestrator.review import ReviewService
from app.scheduler.dispatcher import TaskDispatcher
from app.storage.events import EventStore
from app.storage.locks import PathLocks
from app.storage.reviews import ReviewStore
from app.storage.tasks import TaskStore

_REGISTRY: dict[str, TaskDispatcher] = {}
_REVIEWS: dict[str, ReviewService] = {}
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
        tasks = TaskStore(settings.state_db)
        events = EventStore(settings.state_db)
        publish_sink = lambda pid, kind, run_id, payload: publish(pid, kind, run_id or "", payload)
        review = ReviewService(
            tasks=tasks,
            reviews=ReviewStore(settings.state_db),
            events=events,
            home=settings.home,
            project_id=project_id,
            project_dir=project_dir,
            publish=publish_sink,
        )
        dispatcher = TaskDispatcher(
            tasks=tasks,
            locks=PathLocks(settings.state_db),
            events=events,
            home=settings.home,
            project_id=project_id,
            project_dir=project_dir,
            publish=publish_sink,
            on_submitted=review.run_review,
        )
        _REGISTRY[project_id] = dispatcher
        _REVIEWS[project_id] = review
        return dispatcher


def review_for(project_id: str) -> ReviewService:
    """取该项目的验收编排；必须先通过 dispatcher_for 初始化。"""
    with _GUARD:
        review = _REVIEWS.get(project_id)
    if review is None:
        raise RuntimeError(f"项目 {project_id} 的验收编排尚未初始化")
    return review


def reset() -> None:
    """仅供测试清空注册表。"""
    with _GUARD:
        _REGISTRY.clear()
        _REVIEWS.clear()


__all__ = ["dispatcher_for", "review_for", "reset"]
