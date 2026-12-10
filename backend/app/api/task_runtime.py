"""任务调度器的进程级注册表。

同一项目只应有一个 TaskDispatcher：API 手动触发与总指挥派活必须共用它，
否则两个实例各自记 running，会重复起同一个任务。
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from app.api.chat import (
    notify_task_escalated,
    notify_task_escalated_to_superior,
    publish,
)
from app.bootstrap.schema import FRAMEWORK_VALID, check_framework
from app.core.config import Settings
from app.domain.project_service import ProjectService
from app.domain.proposal import STATUS_PENDING, TYPE_LESSON_DISPOSAL
from app.domain.task import Task
from app.models import config as model_config
from app.models.usage import UsageTags
from app.orchestrator.lessons import LessonService
from app.orchestrator.proposals import ProposalService
from app.orchestrator.review import ReviewService
from app.orchestrator.supervision import SupervisionService
from app.orchestrator.tasks import TaskPort
from app.runtime import executor
from app.scheduler.dispatcher import TaskDispatcher
from app.storage.events import EventStore
from app.storage.lessons import LessonStore
from app.storage.locks import PathLocks
from app.storage.proposals import ProposalStore
from app.storage.reviews import ReviewStore
from app.storage.tasks import TaskStore

_REGISTRY: dict[str, TaskDispatcher] = {}
_REVIEWS: dict[str, ReviewService] = {}
_SUPERVISIONS: dict[str, SupervisionService] = {}
_LESSONS: dict[str, LessonService] = {}
_GUARD = threading.Lock()


def _default_role_runner(
    *,
    task: Task,
    role_id: str,
    role_model: str,
    project_dir: Path,
    home: Path,
    on_event: Callable[[dict], None],
    dispatch_port: object | None,
) -> executor.TaskRun:
    """默认跑角色端口：解析模型配置 + 跑角色。

    组合模型接入层与 Agent 运行时，是唯一知道这两层的胶水；调度层只注入端口、
    不认识它们。on_event/dispatch_port 调用时从调度层透传，SSE 增量与派活工具
    不能固化在构造期，否则每次运行都会丢掉。
    """
    resolved = model_config.resolve(
        home,
        project_model=model_config.read_project_model_field(project_dir),
        role_model=role_model,
    )
    return executor.run_task(
        resolved,
        project_dir=project_dir,
        task=task,
        role_id=role_id,
        dispatch=dispatch_port,
        tags=UsageTags(project_id=task.project_id, role_id=role_id, task_id=task.id),
        on_event=on_event,
    )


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

        proposal_store = ProposalStore(settings.state_db)
        proposal_service = ProposalService(proposal_store, project_dir)

        def proposal_port(entries: list[dict], reason: str) -> None:
            """经验候选转成待审提案；已进 pending 提案的 candidate 不重复提交。"""
            pending = proposal_store.list_for_project(project_id, STATUS_PENDING)
            known: set[str] = set()
            for item in pending:
                if item.type == TYPE_LESSON_DISPOSAL:
                    known.update(e.candidate_id for e in item.entries)
            fresh = [e for e in entries if e.get("candidate_id") not in known]
            if fresh:
                proposal_service.create_lesson_disposal(project_id, fresh, reason)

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
            on_escalated=lambda task, reason: notify_task_escalated(
                project_id, task=task, reason=reason
            ),
            proposal_port=proposal_port,
            role_runner=_default_role_runner,
        )
        # 派活端口要拿 dispatcher 本身，只能在 dispatcher 建好之后回填
        if check_framework(project_dir)[0] == FRAMEWORK_VALID:
            dispatcher.attach_dispatch_port(
                TaskPort(store=tasks, dispatcher=dispatcher, project_dir=project_dir)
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
            on_escalated=lambda moved: notify_task_escalated_to_superior(
                project_id, task=moved, reason=moved.summary or "复盘决定升级"
            ),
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


def recover_all(settings: Settings, projects: ProjectService) -> dict[str, list[str]]:
    """启动时把各项目残留的 running 任务接着跑；返回 project_id -> 恢复的任务 id。

    单个项目恢复失败不能拖垮整个服务启动，所以逐个兜住异常并跳过。
    """
    recovered: dict[str, list[str]] = {}
    # 上进程的线程已随进程消失，残留锁只会误挡重启后的任务；先清干净再恢复。
    PathLocks(settings.state_db).clear_all()
    for project in projects.list():
        try:
            dispatcher = dispatcher_for(project.id, settings=settings, projects=projects)
            ids = dispatcher.recover()
        except Exception:  # noqa: BLE001 - 项目损坏或框架未就绪时跳过，下次启动再试
            continue
        if ids:
            recovered[project.id] = ids
    return recovered


def reset() -> None:
    """仅供测试清空注册表。"""
    with _GUARD:
        _REGISTRY.clear()
        _REVIEWS.clear()
        _SUPERVISIONS.clear()
        _LESSONS.clear()


__all__ = [
    "dispatcher_for",
    "lesson_for",
    "recover_all",
    "reset",
    "review_for",
    "supervision_for",
]
