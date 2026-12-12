"""上级复盘编排：草案给人确认，确认后按决定带着复盘结论离开 supervising。

只依赖领域层、存储层与运行时草案入口，不碰 Web 框架、不碰调度器。
确认后若要重新执行（rework/reassign），通过注入的 on_decided 回调交给调度层，
避免编排层反向依赖调度层。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from app.bootstrap.schema import load_framework
from app.domain import task as t
from app.domain.chat import SESSION_COMMANDER
from app.domain.supervision import (
    SupervisionError,
    SupervisionReview,
)
from app.models import config as model_config
from app.models.usage import UsageTags
from app.runtime import supervision as supervision_runtime
from app.storage.events import EventStore
from app.storage.reviews import ReviewStore
from app.storage.tasks import TaskStore

# 决定后的调度回调：只认领域层 Task，由 API 层接线到 dispatcher
DecidedHook = Callable[[t.Task], None]
# 升级回调：任务已上移一级并由 API 层通知新层级，编排层不碰 Web
EscalatedHook = Callable[[t.Task], None]


class SupervisionServiceError(RuntimeError):
    """复盘阶段的用户可见错误。"""


class SupervisionService:
    """把复盘草案与人确认编排成确定性状态迁移。"""

    def __init__(
        self,
        *,
        tasks: TaskStore,
        reviews: ReviewStore,
        events: EventStore,
        home: Path,
        project_id: str,
        project_dir: Path,
        on_decided: DecidedHook | None = None,
        on_escalated: EscalatedHook | None = None,
    ) -> None:
        self._tasks = tasks
        self._reviews = reviews
        self._events = events
        self._home = home
        self._project_id = project_id
        self._project_dir = project_dir
        self._on_decided = on_decided
        self._on_escalated = on_escalated

    def draft(self, task: t.Task, timeout: float = 30.0) -> dict[str, Any]:
        """派单人出复盘草案；只有 supervising 状态才能复盘。

        派单人是总指挥时用项目模型，是某个角色时用该角色自己的模型——复盘责任链
        与执行链对齐，不能让总指挥替别人反思。
        """
        self._require_supervising(task)
        dispatcher = task.dispatched_by or SESSION_COMMANDER
        role_model: Any = None
        dispatcher_title = "总指挥"
        if dispatcher != SESSION_COMMANDER:
            role = load_framework(self._project_dir).role(dispatcher)
            if role is not None:
                dispatcher_title = role.title
                role_model = role.definition.get("model") or "inherit"
        resolved = model_config.resolve(
            self._home,
            project_model=model_config.read_project_model_field(self._project_dir),
            role_model=role_model,
        )
        review = self._reviews.get(self._project_id, task.id) or {}
        return supervision_runtime.draft_review(
            resolved,
            title=task.title,
            criteria=task.acceptance_criteria,
            issues="、".join(review.get("issues") or []) or review.get("summary") or "",
            summary=task.summary,
            dispatcher=dispatcher_title,
            tags=UsageTags(project_id=task.project_id, task_id=task.id),
            timeout=timeout,
        )

    def confirm(
        self,
        task: t.Task,
        payload: dict[str, Any],
        *,
        decided_by: str = "human",
    ) -> t.Task:
        """人确认复盘：supervising → rework/assigned/escalated，复盘与迁移同事务。"""
        self._require_supervising(task)
        try:
            review = SupervisionReview(
                task_definition=str(payload.get("task_definition") or ""),
                assignment=str(payload.get("assignment") or ""),
                support=str(payload.get("support") or ""),
                organization=str(payload.get("organization") or ""),
                conclusion=str(payload.get("conclusion") or ""),
                decision=str(payload.get("decision") or ""),
            )
            review.validate()
        except SupervisionError as exc:
            raise SupervisionServiceError(str(exc)) from exc

        moved = self._tasks.transition(
            project_id=self._project_id,
            task_id=task.id,
            target=review.decision,
            actor_type="human",
            actor_id=decided_by,
            reason=review.conclusion,
            supervision=review.to_payload(),
        )
        if review.decision in (t.REWORK, t.ASSIGNED) and self._on_decided is not None:
            # rework/assigned 需要重新起 run；escalated 等人处置，不自动跑。
            self._on_decided(moved)
        elif review.decision == t.ESCALATED:
            moved = self._escalate_one_level(moved, review.conclusion)
        return moved

    def _escalate_one_level(self, task: t.Task, conclusion: str) -> t.Task:
        """升级决定：沿组织树上移一级，改写处理层级并通知新层级接手。

        到组织树根（总指挥）就停：它没有上级，通知链路保持人可控。
        返回改写后的 task，供 confirm 作为最终结果返回（否则层级变更对调用方不可见）。
        """
        framework = load_framework(self._project_dir)
        dispatcher = task.dispatched_by or SESSION_COMMANDER
        superior = (
            None
            if dispatcher == SESSION_COMMANDER
            else framework.superior_of(dispatcher)
        )
        if superior is None:
            return task  # 根层级无从再升，保持原样等人处置
        moved = self._tasks.redirect_dispatcher(
            project_id=self._project_id,
            task_id=task.id,
            new_dispatcher=superior,
            reason=conclusion,
        )
        if self._on_escalated is not None:
            # redirected 后的 task.dispatched_by 已是上级，通知链路据此送达新层级。
            self._on_escalated(moved)
        return moved

    def detail(self, task: t.Task) -> dict[str, Any]:
        """任务详情页：复盘时给人看检查意见与执行摘要，作为四项复盘的依据。"""
        review = self._reviews.get(self._project_id, task.id) or {}
        # 按任务直查全量，不能用 after(0)——它带 500 条回放上限，项目事件一多复盘就查不全。
        reviewed = self._events.for_task(
            self._project_id, task.id, type="supervision.reviewed"
        )
        return {
            "review": review,
            "summary": task.summary,
            "acceptance_criteria": task.acceptance_criteria,
            "reviewed": reviewed,
        }

    @staticmethod
    def _require_supervising(task: t.Task) -> None:
        if task.state != t.SUPERVISING:
            raise SupervisionServiceError(f"只有复盘中的任务能操作，当前是 {task.state}")


__all__ = ["EscalatedHook", "SupervisionService", "SupervisionServiceError"]
