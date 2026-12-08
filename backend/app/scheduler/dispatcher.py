"""最小调度器：把已指派的任务跑起来。

M1 的范围（用户拍板）：异角色并行用线程、写冲突靠 PathLocks 排队、
总指挥派活时自己标执行时机；总指挥统筹资源的「等齐再放行、执行期锁定」屏障只留接口，
M2 再实现。刻意不做数据库队列轮询：本地单用户，重启后不自动恢复 running
是可接受的，写纸条排队只会多一层用不上的机制。

任务提交后如何验收不归调度层管：通过 on_submitted 回调交给编排层（M2 的
ReviewService）。调度层只认领域层的 Task，回调在 API 层接线，避免下层依赖上层。
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from pathlib import Path

from app.bootstrap.schema import Framework, load_framework
from app.domain.task import (
    DISPATCH_NOW,
    ASSIGNED,
    BLOCKED,
    RUNNING,
    SUBMITTED,
    Task,
    TaskError,
)
from app.models import config as model_config
from app.models.config import ResolvedModel
from app.runtime import executor
from app.storage.events import EventStore
from app.storage.locks import LockError, LockTimeout, PathLocks
from app.storage.tasks import TaskStore

EventSink = Callable[[str, str, str | None, dict], None]
# 提交后的验收回调：只认领域层 Task，由编排层实现，调度层不反向依赖编排层
SubmittedHook = Callable[[Task], None]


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
        on_submitted: SubmittedHook | None = None,
    ) -> None:
        self._tasks = tasks
        self._locks = locks
        self._events = events
        self._home = home
        self._project_id = project_id
        self._project_dir = project_dir
        self._publish = publish
        self._on_submitted = on_submitted
        self._running: dict[str, str] = {}  # task_id -> run_id
        self._guard = threading.Lock()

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

    def _start(self, task: Task, framework: Framework) -> bool:
        with self._guard:
            if task.id in self._running:
                return False
            run_id = f"run_{task.id}_{uuid.uuid4().hex[:12]}"
            self._running[task.id] = run_id

        thread = threading.Thread(
            target=self._run,
            args=(task.id, run_id, framework),
            name=f"task-{run_id}",
            daemon=True,
        )
        thread.start()
        return True

    def _run(self, task_id: str, run_id: str, framework: Framework) -> None:
        """后台线程主体：申请写锁 → 起运行 → 提交状态 → 释放锁，异常都要可见。"""
        task = self._tasks.get(self._project_id, task_id)
        role = framework.role(task.assignee_role_id or "") if task else None
        if task is None or role is None:  # pragma: no cover
            if task:
                self._block(task, run_id, "指派的角色已不存在")
            self._finish(task_id)
            return
        acquired: list[str] = []
        try:
            resolved = model_config.resolve(
                self._home,
                project_model=model_config.read_project_model_field(self._project_dir),
                role_model=role.definition.get("model") or "inherit",
            )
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
            else:
                # 总指挥资源统筹屏障接口：M2 在这里等齐依赖任务、执行期锁定
                self._barrier(task, run_id)

            turn = executor.run_task(
                resolved,
                project_dir=self._project_dir,
                task=task,
                role_id=task.assignee_role_id or "",
                on_event=lambda event: self._forward(task.id, run_id, event),
            )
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

    def _barrier(self, task: Task, run_id: str) -> None:
        """总指挥资源统筹屏障接口：M2 实现「等齐再放行、执行期锁定」，M1 空实现。"""
        # shortcut: M1 无屏障；M2 在这里等齐依赖任务并在执行期禁止写入

    def _forward(self, task_id: str, run_id: str, event: dict) -> None:
        kind = event.get("kind")
        if kind == "message.delta":
            self._publish(self._project_id, "task.delta", run_id, {"task_id": task_id, "text": event.get("content") or ""})
        elif kind == "tool.call":
            self._publish(self._project_id, "task.tool", run_id, {"task_id": task_id, "tool": event.get("name")})
        elif kind == "tool.result":
            self._publish(self._project_id, "task.tool", run_id, {"task_id": task_id, "tool": event.get("name"), "result": str(event.get("result") or "")[:4000]})

    def _block(self, task: Task, run_id: str, reason: str) -> None:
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

    def _finish(self, task_id: str) -> None:
        with self._guard:
            self._running.pop(task_id, None)


def _write_paths(definition: dict) -> list[str]:
    boundaries = definition.get("boundaries") or {}
    if not isinstance(boundaries, dict):
        return []
    raw = boundaries.get("write") or []
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw if isinstance(item, str)]


__all__ = ["DispatcherError", "TaskDispatcher"]
