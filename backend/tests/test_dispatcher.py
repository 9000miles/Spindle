"""最小调度器测试：执行时机分流、写锁排队、提交后状态迁移。

模型调用点在 executor.run_task 上打桩，测的是调度本身，不联网、不跑假图。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from app.bootstrap.schema import load_framework
from app.domain import task as t
from app.scheduler.dispatcher import DispatcherError, TaskDispatcher
from app.storage.events import EventStore
from app.storage.locks import PathLocks
from app.storage.tasks import TaskStore

from test_bootstrap import (  # type: ignore[import-not-found]
    COMMANDER_ROLE,
    ORGANIZATION_YAML,
    PROJECT_YAML,
    WRITER_ROLE,
)


def _project(tmp_path: Path) -> Path:
    spindle = tmp_path / ".spindle"
    (spindle / "roles" / "commander").mkdir(parents=True)
    (spindle / "roles" / "writer").mkdir(parents=True)
    (spindle / "project.yaml").write_text(PROJECT_YAML, encoding="utf-8")
    (spindle / "organization.yaml").write_text(ORGANIZATION_YAML, encoding="utf-8")
    (spindle / "roles" / "commander" / "role.yaml").write_text(COMMANDER_ROLE, encoding="utf-8")
    (spindle / "roles" / "writer" / "role.yaml").write_text(WRITER_ROLE, encoding="utf-8")
    (tmp_path / "docs").mkdir(exist_ok=True)
    return tmp_path


def _dispatcher(
    tmp_path: Path,
    project_dir: Path,
    events: list[Any] | None = None,
    *,
    retry_delay: float = t.RETRY_DELAY_SECONDS,
    on_escalated: Any | None = None,
    on_submitted: Any | None = None,
) -> TaskDispatcher:
    published: list[Any] = events if events is not None else []
    return TaskDispatcher(
        tasks=TaskStore(tmp_path / "state.db"),
        locks=PathLocks(tmp_path / "state.db"),
        events=EventStore(tmp_path / "state.db"),
        home=tmp_path / "home",
        project_id="p1",
        project_dir=project_dir,
        publish=lambda pid, kind, run_id, payload: published.append((kind, payload)),
        retry_delay=retry_delay,
        on_escalated=on_escalated,
        on_submitted=on_submitted,
    )


def _assigned(
    tmp_path: Path, *, mode: str = t.DISPATCH_NOW, assignee: str = "writer"
) -> t.Task:
    task = TaskStore(tmp_path / "state.db").create(
        project_id="p1",
        title="写文档",
        acceptance_criteria="有 README",
        assignee_role_id=assignee,
        dispatch_mode=mode,
    )
    return TaskStore(tmp_path / "state.db").transition(
        project_id="p1", task_id=task.id, target=t.ASSIGNED, actor_type="commander"
    )


class _Submitted:
    submitted = True
    summary = "写完了"
    artifact_paths = ["docs/README.md"]
    lesson_candidates: list[str] = []


class _NotSubmitted:
    submitted = False
    summary = ""
    artifact_paths: list[str] = []
    lesson_candidates: list[str] = []


def test_deferred_task_does_not_start(tmp_path: Path) -> None:
    """记着不自动开工，只留一条 deferred 事件等放行。"""
    project_dir = _project(tmp_path)
    dispatcher = _dispatcher(tmp_path, project_dir)
    task = _assigned(tmp_path, mode=t.DISPATCH_REMEMBER)
    assert dispatcher.dispatch(task) is False
    assert dispatcher.current_runs() == {}
    assert task.state == t.ASSIGNED
    events = EventStore(tmp_path / "state.db").after("p1", 0)
    assert any(e["type"] == "task.deferred" and e["task_id"] == task.id for e in events)


def test_same_role_serial_queue(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """同角色串行：第二条任务入队，第一条收尾后自动接上（含插队排队首）。"""
    import app.scheduler.dispatcher as dm

    import threading

    monkeypatch.setattr(dm.model_config, "resolve", lambda *a, **k: object())
    started: list[str] = []
    release_first = threading.Event()

    def fake_run(model, *, task, **kwargs):
        started.append(task.id)
        if len(started) == 1:
            release_first.wait(5)  # 让第一条停住，才能观察后面的排队
        return _Submitted()

    monkeypatch.setattr(dm.executor, "run_task", fake_run)
    project_dir = _project(tmp_path)
    dispatcher = _dispatcher(tmp_path, project_dir)

    first = _assigned(tmp_path, mode=t.DISPATCH_NOW)
    assert dispatcher.dispatch(first) is True

    second = _assigned(tmp_path, mode=t.DISPATCH_QUEUED)
    third = _assigned(tmp_path, mode=t.DISPATCH_NOW)  # 插队：应排在 second 前面
    assert dispatcher.dispatch(second) is False
    assert dispatcher.dispatch(third) is False
    assert set(dispatcher.current_runs()) == {first.id}

    release_first.set()  # 放第一条收尾，队列自动接上
    deadline = time.time() + 8
    while time.time() < deadline:
        if len(started) >= 3:
            break
        time.sleep(0.02)
    assert started[:3] == [first.id, third.id, second.id]  # 插队跑到排队前面
    # 队列链路是异步的，第三个可能被接起，等到全部空闲再断言
    deadline = time.time() + 5
    while time.time() < deadline and dispatcher.current_runs():
        time.sleep(0.02)
    assert dispatcher.current_runs() == {}


def test_now_task_runs_and_submits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """马上干：跑完模型后显式提交，状态从 assigned 走到 submitted。"""
    import app.scheduler.dispatcher as dispatcher_module

    monkeypatch.setattr(dispatcher_module.model_config, "resolve", lambda *a, **k: object())
    monkeypatch.setattr(dispatcher_module.executor, "run_task", lambda *a, **k: _Submitted())

    project_dir = _project(tmp_path)
    dispatcher = _dispatcher(tmp_path, project_dir)
    task = _assigned(tmp_path)
    assert dispatcher.dispatch(task) is True

    import time

    deadline = time.time() + 5
    while time.time() < deadline:
        moved = TaskStore(tmp_path / "state.db").get("p1", task.id)
        if (moved is not None and moved.state in (t.SUBMITTED, t.BLOCKED)) and not dispatcher.current_runs():
            break
        time.sleep(0.02)
    moved = TaskStore(tmp_path / "state.db").get("p1", task.id)
    assert moved is not None
    assert moved.state == t.SUBMITTED
    assert moved.summary == "写完了"
    assert dispatcher.current_runs() == {}


def _wait_state(
    tmp_path: Path, task_id: str, states: tuple[str, ...], *, timeout: float = 10
) -> t.Task:
    """等任务落到目标状态之一；超时返回最后看到的快照，由断言给出真实值。"""
    import time

    deadline = time.time() + timeout
    moved = TaskStore(tmp_path / "state.db").get("p1", task_id)
    while time.time() < deadline:
        moved = TaskStore(tmp_path / "state.db").get("p1", task_id)
        if moved is not None and moved.state in states:
            return moved
        time.sleep(0.02)
    assert moved is not None
    return moved


def test_no_submit_is_retried_then_escalated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """角色不提交就进 blocked，但 blocked 不是死路：重试用尽才推进复盘。"""
    import app.scheduler.dispatcher as dispatcher_module

    calls: list[int] = []
    monkeypatch.setattr(dispatcher_module.model_config, "resolve", lambda *a, **k: object())
    monkeypatch.setattr(
        dispatcher_module.executor,
        "run_task",
        lambda *a, **k: (calls.append(1), _NotSubmitted())[1],
    )

    project_dir = _project(tmp_path)
    escalated: list[str] = []
    dispatcher = _dispatcher(
        tmp_path,
        project_dir,
        retry_delay=0.01,
        on_escalated=lambda task, reason: escalated.append(task.id),
    )
    task = _assigned(tmp_path)
    dispatcher.dispatch(task)

    moved = _wait_state(tmp_path, task.id, (t.SUPERVISING,))
    assert moved.state == t.SUPERVISING
    assert moved.attempt == t.RETRY_LIMIT + 1
    assert len(calls) == t.RETRY_LIMIT + 1  # 首次 + 2 次重试
    # 状态先落库、回调紧随其后，两者不同步，等一小会儿再看上报是否送达
    deadline = time.time() + 5
    while time.time() < deadline and not escalated:
        time.sleep(0.02)
    assert escalated == [task.id]

    types = [row["type"] for row in EventStore(tmp_path / "state.db").after("p1", 0)]
    assert types.count("task.retry_scheduled") == t.RETRY_LIMIT
    assert "task.escalated" in types


def test_retry_recovers_when_failure_is_transient(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """偶发失败重跑一次就成：不必惊动派单人。"""
    import app.scheduler.dispatcher as dispatcher_module

    results = [_NotSubmitted(), _Submitted()]

    def flaky(*_a: Any, **_k: Any) -> Any:
        return results.pop(0) if results else _Submitted()

    monkeypatch.setattr(dispatcher_module.model_config, "resolve", lambda *a, **k: object())
    monkeypatch.setattr(dispatcher_module.executor, "run_task", flaky)

    project_dir = _project(tmp_path)
    escalated: list[str] = []
    dispatcher = _dispatcher(
        tmp_path,
        project_dir,
        retry_delay=0.01,
        on_escalated=lambda task, reason: escalated.append(task.id),
    )
    task = _assigned(tmp_path)
    dispatcher.dispatch(task)

    moved = _wait_state(tmp_path, task.id, (t.SUBMITTED, t.SUPERVISING))
    assert moved.state == t.SUBMITTED
    assert moved.attempt == 2
    assert escalated == []


def test_lock_conflict_blocks_task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """另一个运行占着写路径时，当前任务进 blocked 并走重试，不硬闯。"""
    import app.scheduler.dispatcher as dispatcher_module

    monkeypatch.setattr(dispatcher_module.model_config, "resolve", lambda *a, **k: object())
    monkeypatch.setattr(dispatcher_module.executor, "run_task", lambda *a, **k: _Submitted())

    project_dir = _project(tmp_path)
    dispatcher = _dispatcher(tmp_path, project_dir, retry_delay=0.01)
    PathLocks(tmp_path / "state.db").acquire(
        project_id="p1", paths=["docs/**"], task_id="other", run_id="other-run"
    )
    task = _assigned(tmp_path)
    dispatcher.dispatch(task)

    moved = _wait_state(tmp_path, task.id, (t.BLOCKED, t.SUPERVISING))
    assert moved.state in (t.BLOCKED, t.SUPERVISING)


def test_manual_trigger_rejects_non_assigned(tmp_path: Path) -> None:
    """只有 assigned 的任务能手动触发，跑起来之后不能再触发第二次。"""
    project_dir = _project(tmp_path)
    dispatcher = _dispatcher(tmp_path, project_dir)
    task = _assigned(tmp_path, mode=t.DISPATCH_QUEUED)
    TaskStore(tmp_path / "state.db").transition(
        project_id="p1", task_id=task.id, target=t.RUNNING, actor_type="system"
    )
    with pytest.raises(DispatcherError):
        dispatcher.start_queued(task.id)


def test_unknown_role_is_rejected(tmp_path: Path) -> None:
    """指派不存在的角色必须报错，不能猜一个默认角色。"""
    project_dir = _project(tmp_path)
    dispatcher = _dispatcher(tmp_path, project_dir)
    task = _assigned(tmp_path, assignee="不存在")
    with pytest.raises(DispatcherError):
        dispatcher.dispatch(task)


def test_cancel_marks_cancelled_and_keeps_dispatcher(tmp_path: Path) -> None:
    """取消只改状态并记事件；派单人信息随任务带出，供上层路由通知。"""
    project_dir = _project(tmp_path)
    published: list[Any] = []
    dispatcher = _dispatcher(tmp_path, project_dir, events=published)
    task = _assigned(tmp_path)

    moved = dispatcher.cancel(task.id, reason="方向变了")

    assert moved.state == t.CANCELLED
    assert moved.dispatched_by == "commander"
    assert any(kind == "task.cancelled" for kind, _ in published)
    with pytest.raises(DispatcherError):
        dispatcher.cancel(task.id)


def test_cancelled_task_discards_late_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """取消后模型仍会跑完；结果必须丢弃，不能把 cancelled 拉回 submitted 或 blocked。"""
    import time

    import app.scheduler.dispatcher as dispatcher_module

    gate = __import__("threading").Event()

    def slow_submit(*_a: Any, **_k: Any) -> Any:
        gate.wait(5)
        return _Submitted()

    monkeypatch.setattr(dispatcher_module.model_config, "resolve", lambda *a, **k: object())
    monkeypatch.setattr(dispatcher_module.executor, "run_task", slow_submit)

    project_dir = _project(tmp_path)
    dispatcher = _dispatcher(tmp_path, project_dir)
    task = _assigned(tmp_path)
    dispatcher.dispatch(task)
    dispatcher.cancel(task.id, reason="不要了")
    gate.set()

    deadline = time.time() + 5
    while time.time() < deadline and dispatcher.current_runs():
        time.sleep(0.02)
    moved = TaskStore(tmp_path / "state.db").get("p1", task.id)
    assert moved is not None
    assert moved.state == t.CANCELLED


def test_cancel_running_task_keeps_role_slot_until_thread_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """取消正在跑的任务不能立刻放角色槽：线程还在跑，新任务不该抢跑。"""
    import time

    import app.scheduler.dispatcher as dispatcher_module

    gate = __import__("threading").Event()
    started: list[str] = []

    project_dir = _project(tmp_path)
    first = _assigned(tmp_path)

    def run(_model: Any, *, task: Any, **_k: Any) -> Any:
        started.append(task.id)
        if task.id == first.id:
            gate.wait(5)  # 被取消的线程仍卡在模型调用里
        return _Submitted()

    monkeypatch.setattr(dispatcher_module.model_config, "resolve", lambda *a, **k: object())
    monkeypatch.setattr(dispatcher_module.executor, "run_task", run)

    dispatcher = _dispatcher(tmp_path, project_dir)
    dispatcher.dispatch(first)
    deadline = time.time() + 5
    while time.time() < deadline and not started:  # 等旧线程真进到模型调用
        time.sleep(0.02)
    dispatcher.cancel(first.id, reason="不要了")
    third = _assigned(tmp_path, mode=t.DISPATCH_NOW)
    dispatcher.dispatch(third)  # 角色槽若被错误释放，这条会立刻抢跑
    time.sleep(0.1)
    assert started == [first.id]  # 旧线程没结束，第三条必须排队
    gate.set()
    deadline = time.time() + 5
    while time.time() < deadline and third.id not in started:
        time.sleep(0.02)
    assert third.id in started  # 旧线程真结束后，队列里的第三条自动接上


def test_recover_restarts_residual_running_task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """进程重启后库里残留的 running 任务要接着跑完，而不是永远卡住。"""
    import time

    import app.scheduler.dispatcher as dispatcher_module

    monkeypatch.setattr(dispatcher_module.model_config, "resolve", lambda *a, **k: object())
    monkeypatch.setattr(dispatcher_module.executor, "run_task", lambda *a, **k: _Submitted())

    project_dir = _project(tmp_path)
    task = _assigned(tmp_path)
    # 模拟上次进程崩在这里：库里是 running，但线程已随进程消失
    TaskStore(tmp_path / "state.db").transition(
        project_id="p1", task_id=task.id, target=t.RUNNING, actor_type="system"
    )
    dispatcher = _dispatcher(tmp_path, project_dir)
    assert dispatcher.recover() == [task.id]

    deadline = time.time() + 5
    while time.time() < deadline:
        moved = TaskStore(tmp_path / "state.db").get("p1", task.id)
        if moved is not None and moved.state == t.SUBMITTED and not dispatcher.current_runs():
            break
        time.sleep(0.02)
    moved = TaskStore(tmp_path / "state.db").get("p1", task.id)
    assert moved is not None
    assert moved.state == t.SUBMITTED


def test_submitted_review_failure_moves_task_visible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """验收回调抛错时任务不能永久停在 submitted，要进 blocked 走失败自愈。"""
    import app.scheduler.dispatcher as dispatcher_module

    monkeypatch.setattr(dispatcher_module.model_config, "resolve", lambda *a, **k: object())
    monkeypatch.setattr(dispatcher_module.executor, "run_task", lambda *a, **k: _Submitted())

    project_dir = _project(tmp_path)
    dispatcher = _dispatcher(
        tmp_path,
        project_dir,
        retry_delay=0.01,
        on_submitted=lambda task: (_ for _ in ()).throw(RuntimeError("检查角色没配模型")),
    )
    task = _assigned(tmp_path)
    dispatcher.dispatch(task)
    moved = _wait_state(tmp_path, task.id, (t.BLOCKED, t.SUPERVISING))
    assert moved.state in (t.BLOCKED, t.SUPERVISING)


def test_recover_restarts_assigned_waiting_barrier(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """进程重启后 assigned 且依赖已齐的任务要重新起跑，不能永远卡住。"""
    import time

    import app.scheduler.dispatcher as dispatcher_module

    monkeypatch.setattr(dispatcher_module.model_config, "resolve", lambda *a, **k: object())
    monkeypatch.setattr(dispatcher_module.executor, "run_task", lambda *a, **k: _Submitted())

    project_dir = _project(tmp_path)
    task = _assigned(tmp_path)  # 无依赖，deps_ready 为真
    dispatcher = _dispatcher(tmp_path, project_dir)
    dispatcher.recover()

    deadline = time.time() + 5
    while time.time() < deadline:
        moved = TaskStore(tmp_path / "state.db").get("p1", task.id)
        if moved is not None and moved.state == t.SUBMITTED:
            break
        time.sleep(0.02)
    moved = TaskStore(tmp_path / "state.db").get("p1", task.id)
    assert moved is not None
    assert moved.state == t.SUBMITTED
