"""失败重试与上报：从 TaskDispatcher 拆出，守住单文件 600 行上限。

这些方法与调度主流程只通过 self 上的状态与 _start 交互，
抽成 mixin 不改变任何行为，也不引入新的依赖方向。
"""

from __future__ import annotations

import threading

from app.bootstrap.schema import load_framework
from app.domain.task import (
    ASSIGNED,
    BLOCKED,
    RETRY_LIMIT,
    SUPERVISING,
    Task,
    TaskError,
    is_deterministic_failure,
    should_retry,
)


class RetryMixin:
    """失败自愈链：还有额度就延时重跑，用完推进复盘并上报派单人。

    依赖 TaskDispatcher 提供的 self._tasks / _events / _publish / _guard /
    _timers / _pending_retry / _running / _retry_delay / _on_escalated / _start。
    """

    def _retry_or_escalate(self, task_id: str, reason: str) -> None:
        """失败后先自愈：还有重试额度就延时重跑，用完才上报派单人。

        attempt 是已尝试次数，是否还能重试由领域层的 should_retry 判定，
        这里只负责「回 assigned → 定时 → 起跑」这条确定性流程。
        """
        task = self._tasks.get(self._project_id, task_id)
        if task is None or task.state != BLOCKED:
            return
        if not should_retry(task.attempt, reason):
            self._escalate(task, reason)
            return

        attempt = task.attempt + 1
        self._tasks.transition(
            project_id=self._project_id,
            task_id=task_id,
            target=ASSIGNED,
            actor_type="system",
            reason=f"运行失败，自动重试（第 {attempt} 次尝试）：{reason}",
            attempt=attempt,
        )
        self._events.append(
            project_id=self._project_id,
            type="task.retry_scheduled",
            task_id=task_id,
            payload={"attempt": attempt, "delay_seconds": self._retry_delay, "reason": reason},
        )
        self._publish(
            self._project_id, "task.retried", task_id,
            {"task_id": task_id, "attempt": attempt, "delay_seconds": self._retry_delay},
        )
        self._schedule_retry(task_id, self._retry_delay)

    def _escalate(self, task: Task, reason: str) -> None:
        """失败上报：推进复盘并把人话失败说明写到任务详情，再通知派单人。

        进复盘而不是直接交给派单人，是为了让处理动作必须带复盘结论，
        不能「知道了，再试一次」这种口头决定绕过管理流程。
        确定性失败（如递归上限）不重试直接上报，reason 要讲清「试了几次、卡在哪、下一步」。
        """
        deterministic = is_deterministic_failure(reason)
        if deterministic:
            headline = f"执行失败（{reason}）。这是重复性策略问题，重试不会改善，已直接上报。"
        else:
            headline = f"重试 {RETRY_LIMIT} 次仍失败，上报派单人：{reason}"
        # 没有执行摘要时写一条人话诊断，避免详情空白让人以为没发生过任何事。
        steps = f"已尝试 {task.attempt} 次。"
        next_step = "下一步：请派单人复盘任务定义、人选、资源或组织，再决定返工/换人/上报。"
        fallback = f"{headline}\n{steps}\n{next_step}"
        summary = task.summary if (task.summary or "").strip() else fallback
        try:
            moved = self._tasks.transition(
                project_id=self._project_id,
                task_id=task.id,
                target=SUPERVISING,
                actor_type="system",
                reason=headline,
                summary=summary,
            )
        except TaskError as exc:
            self._events.append(
                project_id=self._project_id,
                type="task.escalation_failed",
                task_id=task.id,
                reason=str(exc),
            )
            return
        self._events.append(
            project_id=self._project_id,
            type="task.escalated",
            task_id=task.id,
            payload={"dispatched_by": task.dispatched_by, "reason": reason, "attempt": task.attempt},
        )
        self._publish(
            self._project_id, "task.escalated", task.id,
            {"task_id": task.id, "dispatched_by": task.dispatched_by, "reason": reason},
        )
        if self._on_escalated is not None:
            try:
                self._on_escalated(moved, reason)
            except Exception as exc:  # noqa: BLE001 - 通知失败不能回滚已落库的上报
                self._events.append(
                    project_id=self._project_id,
                    type="task.escalation_notify_failed",
                    task_id=task.id,
                    reason=str(exc),
                )

    def _schedule_retry(self, task_id: str, delay: float) -> None:
        """延后重跑；同一任务只保留一个定时器，避免多次失败叠出多个线程。"""
        with self._guard:
            old = self._timers.pop(task_id, None)
            if old is not None:
                old.cancel()
            timer = threading.Timer(delay, self._fire_retry, args=(task_id,))
            timer.daemon = True
            self._timers[task_id] = timer
        timer.start()

    def _fire_retry(self, task_id: str) -> None:
        with self._guard:
            self._timers.pop(task_id, None)
            still_running = task_id in self._running
            if still_running:
                # 上一轮线程还没退出（重试间隔很短时会撞上），此刻 _start 会被去重挡掉。
                # 先记下来，等 _finish 收尾时立刻补跑，不靠再等一个间隔。
                self._pending_retry.add(task_id)
                return
        task = self._tasks.get(self._project_id, task_id)
        if task is None or task.state != ASSIGNED:
            return  # 期间被取消或已有人工处理，不再自动跑
        self._start(task, load_framework(self._project_dir))


__all__ = ["RetryMixin"]
