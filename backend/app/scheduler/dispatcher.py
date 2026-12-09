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
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.bootstrap.schema import MEMORY_FILE, Framework, FrameworkError, load_framework
from app.domain.task import (
    DISPATCH_NOW,
    DISPATCH_PIGGYBACK,
    DISPATCH_REMEMBER,
    ACCEPTED,
    ASSIGNED,
    AWAITING_HUMAN,
    BLOCKED,
    CANCELLED,
    RETRY_DELAY_SECONDS,
    REVIEWING,
    REWORK,
    RUNNING,
    SUBMITTED,
    TASK_KIND_MEMORY_UPDATE,
    TERMINAL,
    Task,
    TaskError,
)
from app.domain.lesson import normalize_candidate_content
from app.scheduler.retry import RetryMixin
from app.storage.events import EventStore
from app.storage.lessons import LessonStore
from app.storage.locks import LockError, LockTimeout, PathLocks
from app.storage.tasks import TaskStore

EventSink = Callable[[str, str, str | None, dict], None]
# 提交后的验收回调：只认领域层 Task，由编排层实现，调度层不反向依赖编排层
SubmittedHook = Callable[[Task], None]
# 重试耗尽的回调：交给编排层通知派单人；调度层不知道会话与提示词
EscalatedHook = Callable[[Task, str], None]
# 跑角色端口：把「解析模型配置 + 跑角色」封成一次调用由 API 层注入。
# 调度层只依赖领域层 Task，返回值按鸭子类型用（只需 submitted/summary/... 属性），
# 不 import 运行时类型，避免调度层反向依赖模型接入层与 Agent 运行时。
RoleRunner = Callable[..., Any]


class DispatcherError(RuntimeError):
    """调度相关的用户可见错误。"""


class TaskDispatcher(RetryMixin):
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
        role_runner: RoleRunner,
        retry_delay: float = RETRY_DELAY_SECONDS,
    ) -> None:
        # 必传关键字参数：漏注在构造期就报 TypeError，杜绝静默空跑（红线）
        self._role_runner = role_runner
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
        self._role_running: dict[str, str] = {}  # role_id -> task_id，同角色串行：只跑一条
        self._queues: dict[str, deque[str]] = {}  # role_id -> 待跑 task_id 队列
        self._waiting: set[str] = set()  # 被屏障拦住、等齐放行的任务
        self._timers: dict[str, threading.Timer] = {}  # task_id -> 待触发的重试定时器
        self._pending_retry: set[str] = set()  # 定时器到点但上一轮还没收尾的任务
        self._guard = threading.Lock()

    def attach_dispatch_port(self, port: Any) -> None:
        """回填角色派活端口；dispatcher 与 TaskPort 互相持有，只能建好后注入。"""
        self._dispatch_port = port

    def dispatch(self, task: Task) -> bool:
        """按执行时机把已指派任务放进该角色的队列；返回是否立刻起了运行。

        同角色串行：一个角色同时只跑一条，其余按 mode 入队，当前任务收尾后自动接上。
        now/piggyback 排队首（插队，但不抢占正在跑的那条），queued 排队尾，
        remember 只记事件不入队，等人或上级放行。
        """
        framework = load_framework(self._project_dir)
        role = framework.role(task.assignee_role_id or "")
        if role is None:
            raise DispatcherError(f"指派的角色不存在：{task.assignee_role_id}")
        if task.dispatch_mode == DISPATCH_REMEMBER:
            self._events.append(
                project_id=self._project_id,
                type="task.deferred",
                task_id=task.id,
                reason="执行时机为记着，不自动开工",
            )
            return False
        return self._start(task, framework, head=task.dispatch_mode in (DISPATCH_NOW, DISPATCH_PIGGYBACK))

    def start_queued(self, task_id: str) -> bool:
        """人显式触发一个排队/捎带/记着的任务；已指派才允许起。"""
        task = self._tasks.get(self._project_id, task_id)
        if task is None:
            raise DispatcherError(f"任务不存在：{task_id}")
        if task.state != ASSIGNED:
            raise DispatcherError(f"只有已指派任务能触发，当前是 {task.state}")
        framework = load_framework(self._project_dir)
        self._dequeue(task)
        return self._start(task, framework, force=True)

    def promote(self, task_id: str) -> bool:
        """把记着/排队的任务调整为立即执行：插到该角色队首，当前跑完立刻做。

        与 start_queued 的 force 抢占不同，这里尊重同角色串行——正在跑的那条不打断，
        否则会白烧一次模型调用。已在运行则无需处理。
        """
        task = self._tasks.get(self._project_id, task_id)
        if task is None:
            raise DispatcherError(f"任务不存在：{task_id}")
        if task.state == RUNNING:
            return False  # 已经在跑，没什么可提升的
        if task.state != ASSIGNED:
            raise DispatcherError(f"只有已指派任务能调整为立即执行，当前是 {task.state}")
        framework = load_framework(self._project_dir)
        self._dequeue(task)  # 先从队尾/原位置摘掉，再插队首
        return self._start(task, framework, head=True)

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
        role_id = moved.assignee_role_id or ""
        with self._guard:
            self._waiting.discard(task_id)
            self._dequeue_locked(role_id, task_id)
            # 不立刻释放角色槽：线程还在跑、还持锁，槽必须由 _finish 在线程真结束后释放。
            # 否则下一条会抢在旧线程前面开工，同角色串行被打破。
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
        # 被屏障拦住的任务状态仍是 assigned，重启后内存 _waiting 没了；
        # 依赖已齐的就重新起跑，没齐的重新 _defer 等下游放行。
        for task in self._tasks.list(self._project_id, state=ASSIGNED):
            if self._tasks.deps_ready(self._project_id, task.id):
                if self._start(task, load_framework(self._project_dir)):
                    recovered.append(task.id)
            else:
                self._defer(task, "进程重启后依赖仍未就绪")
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

    def _dequeue(self, task: Task) -> None:
        """人显式放行时，把任务从它角色的队列里摘掉（不在就忽略）。"""
        role_id = task.assignee_role_id or ""
        with self._guard:
            self._dequeue_locked(role_id, task.id)

    def _dequeue_locked(self, role_id: str, task_id: str) -> None:
        queue = self._queues.get(role_id)
        if queue is None:
            return
        try:
            queue.remove(task_id)
        except ValueError:
            pass
        if not queue:
            self._queues.pop(role_id, None)

    def _start(
        self,
        task: Task,
        framework: Framework,
        *,
        resume: bool = False,
        head: bool = False,
        force: bool = False,
    ) -> bool:
        # 屏障：依赖任务全 accepted 才放行，没齐就拦住，绝不带着未完成依赖开工。
        if not resume and not self._tasks.deps_ready(self._project_id, task.id):
            return self._defer(task, "依赖任务尚未全部验收通过")

        role_id = task.assignee_role_id or ""
        with self._guard:
            if task.id in self._running:
                return False
            current = self._role_running.get(role_id)
            # resume 是进程重启后重挂那些库里已是 running 的任务，必须直接重起线程，
            # 不能被当成新任务排进队列（否则状态停在 running 却永远不跑）。
            if not force and not resume and current is not None and current != task.id:
                # 角色正忙：入队，等它手头这条收尾后自动接上（同角色串行）。
                queue = self._queues.setdefault(role_id, deque())
                if task.id not in queue:
                    if head:
                        queue.appendleft(task.id)
                    else:
                        queue.append(task.id)
                    self._events.append(
                        project_id=self._project_id,
                        type="task.queued",
                        task_id=task.id,
                        reason=f"角色 {role_id} 正忙，按执行时机排队",
                    )
                return False
            self._dequeue_locked(role_id, task.id)
            self._role_running[role_id] = task.id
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
        stop_renew: threading.Event | None = None
        renew_thread: threading.Thread | None = None
        try:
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

            # 记忆更新只写目标角色自己的 MEMORY.md，与 runtime/memory_update.py:49 保持一致；
            # 不能用角色的 write boundaries（那是任务产物的写边界，会放行别的路径）。
            if task.kind == TASK_KIND_MEMORY_UPDATE:
                write_paths = [f".spindle/roles/{task.assignee_role_id}/{MEMORY_FILE}"]
            else:
                write_paths = _write_paths(role.definition)
            if write_paths:
                acquired = self._locks.acquire(
                    project_id=self._project_id,
                    paths=write_paths,
                    task_id=task.id,
                    run_id=run_id,
                )
            # 长任务会超过锁租期：后台定时续租，避免锁过期后被别人并行写入
            if acquired:
                stop_renew = threading.Event()
                renew_thread = threading.Thread(
                    target=self._locks.renew_loop,
                    args=(run_id,),
                    kwargs={"stop": stop_renew.is_set},
                    name=f"renew-{run_id}",
                    daemon=True,
                )
                renew_thread.start()
            # 拿到锁（或无需锁）才放行：等齐在 _start 完成，这里播报执行期锁定
            self._barrier(task, run_id, acquired)

            # 解析模型 + 跑角色是注入端口的事；on_event/dispatch_port 必须调用时透传：
            # 前者承载 SSE 流式增量，后者是角色派活工具，构造期固化会丢掉两者。
            turn = self._role_runner(
                task=task,
                role_id=task.assignee_role_id or "",
                role_model=role.definition.get("model") or "inherit",
                project_dir=self._project_dir,
                home=self._home,
                on_event=lambda event: self._forward(task.id, run_id, event),
                dispatch_port=self._dispatch_port,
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
            if task.kind == TASK_KIND_MEMORY_UPDATE:
                # 审核已由人对经验候选做完，记忆更新跳过检查/人确认；状态机不允许
                # submitted 直接到 accepted，故走合法的两跳（不触发任何验收回调）。
                self._tasks.transition(
                    project_id=self._project_id,
                    task_id=task.id,
                    target=REVIEWING,
                    actor_type="system",
                    reason="记忆更新免检",
                )
                self._tasks.transition(
                    project_id=self._project_id,
                    task_id=task.id,
                    target=AWAITING_HUMAN,
                    actor_type="system",
                    reason="记忆更新免检",
                )
                self._tasks.transition(
                    project_id=self._project_id,
                    task_id=task.id,
                    target=ACCEPTED,
                    actor_type="system",
                    reason="记忆更新已写入",
                )
                self._publish(
                    self._project_id, "task.accepted", run_id,
                    {"task_id": task.id, "decided_by": "system"},
                )
            elif self._on_submitted is not None:
                submitted = self._tasks.get(self._project_id, task.id) or task
                try:
                    self._on_submitted(submitted)
                except Exception as exc:  # noqa: BLE001 - 回调来自编排层，错误要落事件而非中断调度
                    # 验收没跑起来不是检查结论，任务不能停在 submitted 永远无人处理；
                    # 转 blocked 走同一条失败自愈链（重试/上报），并记事件让人看得见。
                    self._events.append(
                        project_id=self._project_id,
                        type="review.failed",
                        task_id=task.id,
                        reason=str(exc),
                    )
                    self._publish(
                        self._project_id, "review.failed", run_id,
                        {"task_id": task.id, "reason": str(exc)},
                    )
                    self._block(submitted, run_id, f"验收失败：{exc}")
        except LockTimeout as exc:
            self._block(task, run_id, str(exc))
        except Exception as exc:
            self._block(task, run_id, str(exc))
        finally:
            if stop_renew is not None:
                stop_renew.set()  # 线程收尾：停续租、放锁，顺序不能反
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
            moved = self._tasks.transition(
                project_id=self._project_id,
                task_id=task.id,
                target=BLOCKED,
                actor_type="system",
                reason=reason,
            )
        except TaskError as exc:
            # 迁移没成功就不能广播"已阻塞"：重读最新状态，终态/人工已处理的直接收手
            latest = self._tasks.get(self._project_id, task.id)
            if latest is None or latest.state in TERMINAL or latest.state == CANCELLED:
                return
            self._events.append(
                project_id=self._project_id,
                type="task.block_failed",
                task_id=task.id,
                reason=f"{exc}；原因为 {reason}",
            )
            return
        self._publish(
            self._project_id, "task.blocked", run_id,
            {"task_id": task.id, "reason": reason},
        )
        # 记忆更新是一次性写入，失败由经验审核重试（候选保持 proposed），不进调度层的重试链。
        if moved.kind == TASK_KIND_MEMORY_UPDATE:
            return
        self._retry_or_escalate(moved.id, reason)

    def _finish(self, task_id: str) -> None:
        """运行收尾：释放角色槽，自动接上该角色队列里的下一条。"""
        task = self._tasks.get(self._project_id, task_id)
        role_id = (task.assignee_role_id or "") if task else ""
        with self._guard:
            self._running.pop(task_id, None)
            self._waiting.discard(task_id)
            if role_id and self._role_running.get(role_id) == task_id:
                self._role_running.pop(role_id, None)
            next_id: str | None = None
            queue = self._queues.get(role_id) if role_id else None
            if queue:
                next_id = queue.popleft()
                if not queue:
                    self._queues.pop(role_id, None)
            due = task_id in self._pending_retry
            if due:
                self._pending_retry.discard(task_id)
        if due:
            self._fire_retry(task_id)  # 上一轮已收尾，补跑那个被撞掉的重试
        if next_id is not None:
            nxt = self._tasks.get(self._project_id, next_id)
            if nxt is not None and nxt.state == ASSIGNED:
                self._start(nxt, load_framework(self._project_dir), force=True)


def _write_paths(definition: dict) -> list[str]:
    boundaries = definition.get("boundaries") or {}
    if not isinstance(boundaries, dict):
        return []
    raw = boundaries.get("write") or []
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw if isinstance(item, str)]


__all__ = ["DispatcherError", "TaskDispatcher"]
