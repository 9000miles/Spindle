"""最小调度器：把已指派的任务跑起来。

异角色并行用线程、写冲突靠 PathLocks 排队、总指挥派活时自己标执行时机。
M2 补上资源统筹屏障：依赖任务全 accepted 才放行（等齐），执行期按写路径锁定。
不做数据库队列轮询；但进程重启后库里残留的 running 任务必须接着干，
由启动时的 recover() 重新起线程（见 main 的 lifespan）。

失败自愈：运行失败先自动重试 RETRY_LIMIT 次（间隔 RETRY_DELAY_SECONDS），
仍失败才把任务推进复盘并回调 on_escalated，由编排层通知派单人。
这条链是「角色自己扛 → 派单人 → 逐级上级」的第一环，所以重试判定用领域层的
should_retry，不在调度层另算一遍。

取消只改状态、不等线程：Python 线程杀不掉，正在跑的模型调用会自然结束，
其提交结果因状态已是 cancelled 被丢弃（见 _run 的终态检查）。

任务提交后的验收、复盘后的重新调度都不归调度层管：通过 on_submitted / on_decided
回调交给编排层。调度层只认领域层的 Task，回调在 API 层接线，避免下层依赖上层。
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from pathlib import Path

from app.bootstrap.schema import Framework, FrameworkError, load_framework
from app.domain.task import (
    DISPATCH_NOW,
    ASSIGNED,
    BLOCKED,
    CANCELLED,
    RETRY_DELAY_SECONDS,
    RETRY_LIMIT,
    REWORK,
    RUNNING,
    SUBMITTED,
    SUPERVISING,
    TERMINAL,
    Task,
    TaskError,
    should_retry,
)
from app.domain.lesson import normalize_candidate_content
from app.models import config as model_config
from app.models.config import ResolvedModel
from app.runtime import executor
from app.storage.events import EventStore
from app.storage.lessons import LessonStore
from app.storage.locks import LockError, LockTimeout, PathLocks
from app.storage.tasks import TaskStore

EventSink = Callable[[str, str, str | None, dict], None]
# 提交后的验收回调：只认领域层 Task，由编排层实现，调度层不反向依赖编排层
SubmittedHook = Callable[[Task], None]
# 重试耗尽的回调：交给编排层通知派单人；调度层不知道会话与提示词
EscalatedHook = Callable[[Task, str], None]


class DispatcherError(RuntimeError):
    """调度相关的用户可见错误。"""


class TaskDispatcher:
    """任务调度：指派即起后台线程，写冲突排队，排队任务等人触发。

    只依赖领域层与存储层，不碰 Web 框架、不碰提示词、不碰模型客户端。
    """

    def __init__(
        self,
        *,
        tasks: TaskStore,
        locks: PathLocks,
        events: EventStore,
        home: Path,
        project_id: str,
        project_dir: Path,
        publish: EventSink,
        lessons: LessonStore | None = None,
        on_submitted: SubmittedHook | None = None,
        on_escalated: EscalatedHook | None = None,
        dispatch_port: Any | None = None,
        retry_delay: float = RETRY_DELAY_SECONDS,
    ) -> None:
        self._tasks = tasks
        self._locks = locks
        self._events = events
        self._lessons = lessons
        self._home = home
        self._project_id = project_id
        self._project_dir = project_dir
        self._publish = publish
        self._on_submitted = on_submitted
        self._on_escalated = on_escalated
        # 角色派活端口：由 API 层注入编排层的 TaskPort，调度层不认识它，只往下传
        self._dispatch_port = dispatch_port
        self._retry_delay = retry_delay
        self._running: dict[str, str] = {}  # task_id -> run_id
        self._waiting: set[str] = set()  # 被屏障拦住、等齐放行的任务
        self._timers: dict[str, threading.Timer] = {}  # task_id -> 待触发的重试定时器
        self._pending_retry: set[str] = set()  # 定时器到点但上一轮还没收尾的任务
        self._guard = threading.Lock()

    def attach_dispatch_port(self, port: Any) -> None:
        """回填角色派活端口；dispatcher 与 TaskPort 互相持有，只能建好后注入。"""
        self._dispatch_port = port

    def dispatch(self, task: Task) -> bool:
        """按执行时机处理一个已指派任务；返回是否真的起了运行。"""
        framework = load_framework(self._project_dir)
        role = framework.role(task.assignee_role_id or "")
        if role is None:
            raise DispatcherError(f"指派的角色不存在：{task.assignee_role_id}")
        if task.dispatch_mode != DISPATCH_NOW:
            self._events.append(
                project_id=self._project_id,
                type="task.deferred",
                task_id=task.id,
                reason=f"执行时机为 {task.dispatch_mode}，不立刻开工",
            )
            return False
        return self._start(task, framework)

    def start_queued(self, task_id: str) -> bool:
        """人显式触发一个排队/捎带任务；已指派才允许起。"""
        task = self._tasks.get(self._project_id, task_id)
        if task is None:
            raise DispatcherError(f"任务不存在：{task_id}")
        if task.state != ASSIGNED:
            raise DispatcherError(f"只有已指派任务能触发，当前是 {task.state}")
        return self._start(task, load_framework(self._project_dir))

    @property
    def project_id(self) -> str:
        return self._project_id

    def current_runs(self) -> dict[str, str]:
        with self._guard:
            return dict(self._running)

    def restart(self, task: Task) -> bool:
        """复盘决定返工后重新起运行；绕过 dispatch_mode，返工必须立刻执行。"""
        return self._start(task, load_framework(self._project_dir))

    def cancel(self, task_id: str, *, reason: str = "", decided_by: str = "human") -> Task:
        """人取消任务：只改状态、不等线程。

        正在跑的模型调用杀不掉，它的提交会在 _run 里因状态已是 cancelled 被丢弃，
        所以这里立即返回，界面不用等一次模型调用跑完。
        """
        task = self._tasks.get(self._project_id, task_id)
        if task is None:
            raise DispatcherError(f"任务不存在：{task_id}")
        if task.state in TERMINAL:
            raise DispatcherError(f"任务已是终态（{task.state}），无法取消")
        moved = self._tasks.transition(
            project_id=self._project_id,
            task_id=task_id,
            target=CANCELLED,
            actor_type="human",
            actor_id=decided_by,
            reason=reason or "人取消任务",
        )
        self._events.append(
            project_id=self._project_id,
            task_id=task_id,
            type="task.cancelled",
            actor_type="human",
            actor_id=decided_by,
            payload={"reason": reason},
        )
        self._publish(
            self._project_id, "task.cancelled", task_id,
            {"task_id": task_id, "title": moved.title, "reason": reason},
        )
        with self._guard:
            self._waiting.discard(task_id)
            pending = self._timers.pop(task_id, None)
        if pending is not None:
            pending.cancel()  # 人取消了就别再自动重试
        return moved

    def recover(self) -> list[str]:
        """进程重启后把库里残留的 running 任务接着跑；返回恢复的任务 id。

        崩溃/断电时线程随进程一起没了，但库里状态仍是 running。启动时重起线程即可，
        不必把任务判失败：角色本来就没提交过结果，从头再跑一遍是正确语义。

        失败重试的定时器也在内存里，重启后同样丢失：blocked 任务在这里重新走一遍
        「还能重试就排期、额度用完就上报」，避免重启把上报链悄悄吞掉。
        """
        recovered: list[str] = []
        for task in self._tasks.list(self._project_id, state=RUNNING):
            if self._start(task, load_framework(self._project_dir), resume=True):
                recovered.append(task.id)
        for task in self._tasks.list(self._project_id, state=BLOCKED):
            self._retry_or_escalate(task.id, "进程重启后恢复失败任务")
        return recovered

    def release_ready(self) -> None:
        """放行等待中的任务：依赖已验收后起运行。

        由人确认任务（accept）后调用；一个运行结束时也会兜底调用一次。
        """
        with self._guard:
            waiting = list(self._waiting)
            self._waiting.clear()
        if not waiting:
            return
        framework = load_framework(self._project_dir)
        for task_id in waiting:
            task = self._tasks.get(self._project_id, task_id)
            if task is not None and task.state in (ASSIGNED, REWORK):
                self._start(task, framework)

    def _defer(self, task: Task, reason: str) -> bool:
        """拦住任务、记一条等待事件；等齐后由 release_ready 放行。"""
        with self._guard:
            self._waiting.add(task.id)
        self._events.append(
            project_id=self._project_id,
            type="barrier.waiting",
            task_id=task.id,
            reason=reason,
        )
        return False

    def _start(self, task: Task, framework: Framework, *, resume: bool = False) -> bool:
        # 屏障：依赖任务全 accepted 才放行，没齐就拦住，绝不带着未完成依赖开工。
        if not resume and not self._tasks.deps_ready(self._project_id, task.id):
            return self._defer(task, "依赖任务尚未全部验收通过")

        with self._guard:
            if task.id in self._running:
                return False
            run_id = f"run_{task.id}_{uuid.uuid4().hex[:12]}"
            self._running[task.id] = run_id

        thread = threading.Thread(
            target=self._run,
            args=(task.id, run_id, framework, resume),
            name=f"task-{run_id}",
            daemon=True,
        )
        thread.start()
        return True

    def _run(self, task_id: str, run_id: str, framework: Framework, resume: bool = False) -> None:
        """后台线程主体：申请写锁 → 起运行 → 提交状态 → 释放锁，异常都要可见。"""
        task = self._tasks.get(self._project_id, task_id)
        role = framework.role(task.assignee_role_id or "") if task else None
        if task is None or role is None:  # pragma: no cover
            if task:
                self._block(task, run_id, "指派的角色已不存在")
            self._finish(task_id)
            self.release_ready()
            return
        acquired: list[str] = []
        try:
            resolved = model_config.resolve(
                self._home,
                project_model=model_config.read_project_model_field(self._project_dir),
                role_model=role.definition.get("model") or "inherit",
            )
            # 恢复运行的任务本来就停在 running，再迁一次是非法自环，跳过。
            if not resume:
                self._tasks.transition(
                    project_id=self._project_id,
                    task_id=task.id,
                    target=RUNNING,
                    actor_type="system",
                    reason="开始执行",
                )
            self._publish(self._project_id, "task.started", run_id, {"task_id": task.id})

            write_paths = _write_paths(role.definition)
            if write_paths:
                acquired = self._locks.acquire(
                    project_id=self._project_id,
                    paths=write_paths,
                    task_id=task.id,
                    run_id=run_id,
                )
            # 拿到锁（或无需锁）才放行：等齐在 _start 完成，这里播报执行期锁定
            self._barrier(task, run_id, acquired)

            turn = executor.run_task(
                resolved,
                project_dir=self._project_dir,
                task=task,
                role_id=task.assignee_role_id or "",
                dispatch=self._dispatch_port,
                on_event=lambda event: self._forward(task.id, run_id, event),
            )
            # 线程杀不掉，取消后模型还会跑完；这时的结果必须丢弃，不能把 cancelled 拉回 submitted/blocked。
            latest = self._tasks.get(self._project_id, task.id)
            if latest is None or latest.state == CANCELLED:
                self._publish(
                    self._project_id, "task.discarded", run_id,
                    {"task_id": task.id, "reason": "任务已取消，丢弃本轮结果"},
                )
                return
            if not turn.submitted:
                raise DispatcherError("角色没有调用 submit_result，任务未提交")

            self._tasks.transition(
                project_id=self._project_id,
                task_id=task.id,
                target=SUBMITTED,
                actor_type="role",
                actor_id=task.assignee_role_id,
                reason="角色显式提交",
                summary=turn.summary,
                artifact_paths=turn.artifact_paths,
            )
            self._publish(
                self._project_id,
                "task.submitted",
                run_id,
                {"task_id": task.id, "summary": turn.summary},
            )
            # 经验候选先落库再记事件：审核页靠库里的候选工作，事件只是通知。
            for raw in turn.lesson_candidates:
                if self._lessons is None:
                    break
                content = normalize_candidate_content(raw)
                candidate = self._lessons.add_candidate(
                    project_id=self._project_id,
                    task_id=task.id,
                    run_id=run_id,
                    role_id=task.assignee_role_id or "",
                    content=content,
                )
                self._events.append(
                    project_id=self._project_id,
                    type="lesson.proposed",
                    actor_type="role",
                    actor_id=task.assignee_role_id,
                    run_id=run_id,
                    task_id=task.id,
                    payload={"candidate_id": candidate.id, "content": content},
                )
                self._publish(
                    self._project_id, "lesson.proposed", run_id,
                    {"task_id": task.id, "candidate_id": candidate.id, "content": content},
                )
            if self._on_submitted is not None:
                # 验收失败不能把已提交任务打回 blocked：它已是 SUBMITTED，
                # 失败要留在那个状态给人看见，所以异常就地吞掉并记事件。
                submitted = self._tasks.get(self._project_id, task.id) or task
                try:
                    self._on_submitted(submitted)
                except Exception as exc:  # noqa: BLE001 - 回调来自编排层，错误要落事件而非中断调度
                    self._events.append(
                        project_id=self._project_id,
                        type="review.failed",
                        task_id=task.id,
                        reason=str(exc),
                    )
                    self._publish(self._project_id, "review.failed", run_id, {"task_id": task.id, "reason": str(exc)})
        except LockTimeout as exc:
            self._block(task, run_id, str(exc))
        except Exception as exc:
            self._block(task, run_id, str(exc))
        finally:
            for path in acquired:
                self._locks.release(run_id)
            self._finish(task_id)
            self.release_ready()

    def _barrier(self, task: Task, run_id: str, write_paths: list[str]) -> None:
        """执行期锁定播报：写路径已在 _run 里通过 PathLocks 独占，这里让前端看得见。

        等齐发生在 _start（依赖未 accepted 不放行），这里不重复检查。
        """
        self._publish(
            self._project_id,
            "barrier.released",
            run_id,
            {"task_id": task.id, "write_paths": write_paths},
        )

    def _forward(self, task_id: str, run_id: str, event: dict) -> None:
        kind = event.get("kind")
        if kind == "message.delta":
            self._publish(self._project_id, "task.delta", run_id, {"task_id": task_id, "text": event.get("content") or ""})
        elif kind == "tool.call":
            self._publish(self._project_id, "task.tool", run_id, {"task_id": task_id, "tool": event.get("name")})
        elif kind == "tool.result":
            self._publish(self._project_id, "task.tool", run_id, {"task_id": task_id, "tool": event.get("name"), "result": str(event.get("result") or "")[:4000]})

    def _block(self, task: Task, run_id: str, reason: str) -> None:
        # 已取消的任务不再改状态：取消是人拍的板，运行失败不能覆盖它
        latest = self._tasks.get(self._project_id, task.id)
        if latest is not None and latest.state == CANCELLED:
            self._publish(
                self._project_id, "task.discarded", run_id,
                {"task_id": task.id, "reason": "任务已取消，丢弃本轮结果"},
            )
            return
        try:
            self._tasks.transition(
                project_id=self._project_id,
                task_id=task.id,
                target=BLOCKED,
                actor_type="system",
                reason=reason,
            )
        except TaskError:
            pass
        self._publish(self._project_id, "task.blocked", run_id, {"task_id": task.id, "reason": reason})
        self._retry_or_escalate(task.id, reason)

    def _retry_or_escalate(self, task_id: str, reason: str) -> None:
        """失败后先自愈：还有重试额度就延时重跑，用完才上报派单人。

        attempt 是已尝试次数，是否还能重试由领域层的 should_retry 判定，
        这里只负责「回 assigned → 定时 → 起跑」这条确定性流程。
        """
        task = self._tasks.get(self._project_id, task_id)
        if task is None or task.state != BLOCKED:
            return
        if not should_retry(task.attempt):
            self._escalate(task, reason)
            return

        attempt = task.attempt + 1
        moved = self._tasks.transition(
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
        _ = moved

    def _escalate(self, task: Task, reason: str) -> None:
        """重试额度用完：推进复盘，并把失败上报给派单人。

        进复盘而不是直接交给派单人，是为了让处理动作必须带四项复盘结论，
        不能「知道了，再试一次」这种口头决定绕过管理流程。
        """
        try:
            moved = self._tasks.transition(
                project_id=self._project_id,
                task_id=task.id,
                target=SUPERVISING,
                actor_type="system",
                reason=f"重试 {RETRY_LIMIT} 次仍失败，上报派单人：{reason}",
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

    def _finish(self, task_id: str) -> None:
        with self._guard:
            self._running.pop(task_id, None)
            self._waiting.discard(task_id)
            due = task_id in self._pending_retry
            if due:
                self._pending_retry.discard(task_id)
        if due:
            self._fire_retry(task_id)  # 上一轮已收尾，补跑那个被撞掉的重试


def _write_paths(definition: dict) -> list[str]:
    boundaries = definition.get("boundaries") or {}
    if not isinstance(boundaries, dict):
        return []
    raw = boundaries.get("write") or []
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw if isinstance(item, str)]


__all__ = ["DispatcherError", "TaskDispatcher"]
