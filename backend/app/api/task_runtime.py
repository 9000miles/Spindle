"""任务调度器的进程级注册表。

同一项目只应有一个 TaskDispatcher：API 手动触发与总指挥派活必须共用它，
否则两个实例各自记 running，会重复起同一个任务。
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from app.api.chat import publish
from app.core.config import Settings
from app.domain.project_service import ProjectService
from app.orchestrator.lessons import LessonService
from app.orchestrator.review import ReviewService
from app.orchestrator.supervision import SupervisionService
from app.scheduler.dispatcher import TaskDispatcher
from app.storage.events import EventStore
from app.storage.lessons import LessonStore
from app.storage.locks import PathLocks
from app.storage.reviews import ReviewStore
from app.storage.tasks import TaskStore

_REGISTRY: dict[str, TaskDispatcher] = {}
_REVIEWS: dict[str, ReviewService] = {}
_SUPERVISIONS: dict[str, SupervisionService] = {}
_LESSONS: dict[str, LessonService] = {}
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
        lessons = LessonStore(settings.state_db)
        publish_sink = lambda pid, kind, run_id, payload: publish(pid, kind, run_id or "", payload)
        review_store = ReviewStore(settings.state_db)
        # 前向声明回调：dispatcher 建好后回填，避免 review 先于 dispatcher 构造
        release_holder: list[Callable[[], None]] = []

        def release_ready() -> None:
            if release_holder:
                release_holder[0]()

        review = ReviewService(
            tasks=tasks,
            reviews=review_store,
            events=events,
            home=settings.home,
            project_id=project_id,
            project_dir=project_dir,
            publish=publish_sink,
            on_settled=release_ready,
        )
        dispatcher = TaskDispatcher(
            tasks=tasks,
            locks=PathLocks(settings.state_db),
            events=events,
            home=settings.home,
            project_id=project_id,
            project_dir=project_dir,
            publish=publish_sink,
            lessons=lessons,
            on_submitted=review.run_review,
        )
        release_holder.append(dispatcher.release_ready)
        lesson_service = LessonService(
            lessons=lessons,
            events=events,
            home=settings.home,
            project_id=project_id,
            project_dir=project_dir,
            publish=publish_sink,
        )
        supervision = SupervisionService(
            tasks=tasks,
            reviews=review_store,
            events=events,
            home=settings.home,
            project_id=project_id,
            project_dir=project_dir,
            on_decided=lambda moved: dispatcher.restart(moved),
        )
        _REGISTRY[project_id] = dispatcher
        _REVIEWS[project_id] = review
        _SUPERVISIONS[project_id] = supervision
        _LESSONS[project_id] = lesson_service
        return dispatcher


def review_for(project_id: str) -> ReviewService:
    """取该项目的验收编排；必须先通过 dispatcher_for 初始化。"""
    with _GUARD:
        review = _REVIEWS.get(project_id)
    if review is None:
        raise RuntimeError(f"项目 {project_id} 的验收编排尚未初始化")
    return review


def supervision_for(project_id: str) -> SupervisionService:
    """取该项目的复盘编排；必须先通过 dispatcher_for 初始化。"""
    with _GUARD:
        service = _SUPERVISIONS.get(project_id)
    if service is None:
        raise RuntimeError(f"项目 {project_id} 的复盘编排尚未初始化")
    return service


def lesson_for(project_id: str) -> LessonService:
    """取该项目的经验审核编排；必须先通过 dispatcher_for 初始化。"""
    with _GUARD:
        service = _LESSONS.get(project_id)
    if service is None:
        raise RuntimeError(f"项目 {project_id} 的经验审核编排尚未初始化")
    return service


def reset() -> None:
    """仅供测试清空注册表。"""
    with _GUARD:
        _REGISTRY.clear()
        _REVIEWS.clear()
        _SUPERVISIONS.clear()
        _LESSONS.clear()


__all__ = ["dispatcher_for", "lesson_for", "reset", "review_for", "supervision_for"]
