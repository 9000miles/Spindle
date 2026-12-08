"""验收编排：任务提交后自动跑检查角色，再由人确认。

只依赖领域层与存储层，不碰 Web 框架。关键门禁：
- 检查角色必须真实存在且不等于执行角色；
- 检查结论由 submit_review 结构化提交，口头"通过"不算；
- 人确认前必须经过检查角色（reviewing → awaiting_human），不能跳步；
- 人驳回进 supervising 先复盘（复盘四项在阶段2补）。

状态迁移本身由 TaskStore.transition 写 task.state_changed 审计事件；
这里 publish 的是语义化的 SSE 通知（review.* / task.awaiting_human 等），两者不重名。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from app.domain import task as t
from app.models import config as model_config
from app.runtime import review as review_runtime
from app.storage.events import EventStore
from app.storage.reviews import ReviewStore
from app.storage.tasks import TaskStore

EventSink = Callable[[str, str, str, dict], None]


class ReviewError(RuntimeError):
    """验收阶段的用户可见错误。"""


class ReviewService:
    """把检查与人确认编排成确定性状态迁移；模型只产出结构化结论。"""

    def __init__(
        self,
        *,
        tasks: TaskStore,
        reviews: ReviewStore,
        events: EventStore,
        home: Path,
        project_id: str,
        project_dir: Path,
        publish: EventSink,
        on_settled: Callable[[], None] | None = None,
    ) -> None:
        self._tasks = tasks
        self._reviews = reviews
        self._events = events
        self._home = home
        self._project_id = project_id
        self._project_dir = project_dir
        self._publish = publish
        self._on_settled = on_settled

    def run_review(self, task: t.Task) -> dict[str, Any]:
        """任务提交后跑一轮检查：submitted → reviewing → awaiting_human/supervising。"""
        reviewer = task.reviewer_role_id
        if not reviewer:
            raise ReviewError("任务没有检查角色，无法验收；请在建任务时指定 reviewer_role_id")
        if reviewer == task.assignee_role_id:
            raise ReviewError("检查角色不能与执行角色相同")

        self._tasks.transition(
            project_id=self._project_id, task_id=task.id, target=t.REVIEWING,
            actor_type="system", reason="安排检查",
        )
        self._emit("review.requested", task.id, {"reviewer_role_id": reviewer})

        resolved = model_config.resolve(
            self._home,
            project_model=model_config.read_project_model_field(self._project_dir),
        )
        result = review_runtime.run_review(
            resolved,
            project_dir=self._project_dir,
            task=task,
            role_id=reviewer,
            on_event=lambda event: self._forward(task.id, event),
        )
        review = result.result
        assert review is not None  # run_review 保证提交，否则抛错
        self._reviews.save(
            project_id=self._project_id, task_id=task.id, result=review, reviewer_role_id=reviewer
        )
        self._events.append(
            project_id=self._project_id,
            task_id=task.id,
            type="review.submitted" if review.passed else "review.rejected",
            actor_type="role",
            actor_id=reviewer,
            payload={"passed": review.passed, "summary": review.summary, "issues": review.issues},
        )

        target = t.AWAITING_HUMAN if review.passed else t.SUPERVISING
        self._tasks.transition(
            project_id=self._project_id, task_id=task.id, target=target,
            actor_type="role", actor_id=reviewer,
            reason="检查通过" if review.passed else "检查不通过，进入上级复盘",
        )
        self._emit("task.awaiting_human" if review.passed else "task.supervising", task.id, {"task_id": task.id})
        final = self._tasks.get(self._project_id, task.id)
        return {"task_id": task.id, "state": final.state if final else "", "passed": review.passed}

    def accept(self, task: t.Task, *, decided_by: str = "human") -> t.Task:
        """人确认通过：awaiting_human → accepted。"""
        if task.state != t.AWAITING_HUMAN:
            raise ReviewError(f"只有等待人确认的任务能确认，当前是 {task.state}")
        moved = self._tasks.transition(
            project_id=self._project_id, task_id=task.id, target=t.ACCEPTED,
            actor_type="human", actor_id=decided_by, reason="人确认通过",
        )
        self._emit("task.accepted", task.id, {"task_id": task.id, "decided_by": decided_by})
        if self._on_settled is not None:
            self._on_settled()  # 依赖已验收，放行被屏障拦住的下游任务
        return moved

    def reject(self, task: t.Task, *, decided_by: str = "human", reason: str = "") -> t.Task:
        """人驳回：awaiting_human → supervising，先复盘不直接返工（阶段2补复盘四项）。"""
        if task.state != t.AWAITING_HUMAN:
            raise ReviewError(f"只有等待人确认的任务能驳回，当前是 {task.state}")
        moved = self._tasks.transition(
            project_id=self._project_id, task_id=task.id, target=t.SUPERVISING,
            actor_type="human", actor_id=decided_by, reason=reason or "人驳回，进入上级复盘",
        )
        self._events.append(
            project_id=self._project_id,
            task_id=task.id,
            type="supervision.requested",
            actor_type="human",
            actor_id=decided_by,
            payload={"reason": reason},
        )
        self._emit("task.supervising", task.id, {"task_id": task.id, "reason": reason})
        return moved

    def review_detail(self, task: t.Task) -> dict[str, Any]:
        """给人确认页看的内容：检查结论 + 任务摘要 + 产出文件清单。"""
        return {
            "review": self._reviews.get(self._project_id, task.id),
            "summary": task.summary,
            "artifact_paths": list(task.artifact_paths),
            "acceptance_criteria": task.acceptance_criteria,
        }

    def _emit(self, type_: str, run_id: str, payload: dict) -> None:
        self._publish(self._project_id, type_, run_id, payload)

    def _forward(self, task_id: str, event: dict[str, Any]) -> None:
        kind = event.get("kind")
        if kind == "message.delta":
            self._emit("review.delta", task_id, {"task_id": task_id, "text": event.get("content") or ""})
        elif kind == "tool.call":
            self._emit("review.tool", task_id, {"task_id": task_id, "tool": event.get("name")})


__all__ = ["ReviewError", "ReviewService"]
