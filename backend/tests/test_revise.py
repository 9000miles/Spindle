"""改任务要求与看自己任务：存储层 revise 不改状态、编排层权限与立即执行。"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from app.domain import task as t
from app.orchestrator.tasks import TaskPort, TaskPortError
from app.scheduler.dispatcher import TaskDispatcher
from app.storage.events import EventStore
from app.storage.locks import PathLocks
from app.storage.tasks import TaskStore

from test_bootstrap import (  # type: ignore[import-not-found]
    COMMANDER_ROLE,
    ORGANIZATION_YAML,
    PROJECT_YAML,
    WRITER_ROLE,
)
from test_dispatcher import _project  # type: ignore[import-not-found]


def _store(tmp_path: Path) -> TaskStore:
    return TaskStore(tmp_path / "state.db")


def _assigned(tmp_path: Path, *, mode: str = t.DISPATCH_REMEMBER) -> t.Task:
    store = _store(tmp_path)
    task = store.create(
        project_id="p1",
        title="写文档",
        acceptance_criteria="旧标准",
        assignee_role_id="writer",
        dispatch_mode=mode,
        dispatched_by="commander",
    )
    return store.transition(
        project_id="p1", task_id=task.id, target=t.ASSIGNED, actor_type="commander"
    )


def _port(tmp_path: Path, project_dir: Path, dispatcher: TaskDispatcher) -> TaskPort:
    return TaskPort(store=_store(tmp_path), dispatcher=dispatcher, project_dir=project_dir)


def _dispatcher(tmp_path: Path, project_dir: Path) -> TaskDispatcher:
    return TaskDispatcher(
        tasks=_store(tmp_path),
        locks=PathLocks(tmp_path / "state.db"),
        events=EventStore(tmp_path / "state.db"),
        home=tmp_path / "home",
        project_id="p1",
        project_dir=project_dir,
        publish=lambda *a: None,
    )


def test_revise_changes_fields_without_state(tmp_path: Path) -> None:
    """改要求不动状态，记一条 task.revised 事件。"""
    project_dir = _project(tmp_path)
    task = _assigned(tmp_path)
    dispatcher = _dispatcher(tmp_path, project_dir)
    port = _port(tmp_path, project_dir, dispatcher)

    out = port.revise(
        task_id=task.id,
        actor_type="human",
        acceptance_criteria="新标准：要有目录",
        dispatch_text="补充说明",
        reason="人改了要求",
    )
    assert out["state"] == t.ASSIGNED
    assert out["acceptance_criteria"] == "新标准：要有目录"
    assert _store(tmp_path).get("p1", task.id).acceptance_criteria == "新标准：要有目录"
    events = EventStore(tmp_path / "state.db").after("p1", 0)
    assert any(e["type"] == "task.revised" and e["task_id"] == task.id for e in events)


def test_revise_uses_new_criteria_next_run(tmp_path: Path) -> None:
    """运行中改要求不改状态；下一轮运行重读任务拿到新标准。"""
    project_dir = _project(tmp_path)
    task = _assigned(tmp_path)
    store = _store(tmp_path)
    transitioned = store.transition(
        project_id="p1", task_id=task.id, target=t.RUNNING, actor_type="system"
    )
    assert transitioned.state == t.RUNNING
    port = _port(tmp_path, project_dir, _dispatcher(tmp_path, project_dir))

    out = port.revise(
        task_id=task.id,
        actor_type="human",
        acceptance_criteria="运行中改的标准",
        reason="人运行中调整",
    )
    assert out["state"] == t.RUNNING  # 状态没被改回 assigned
    assert store.get("p1", task.id).acceptance_criteria == "运行中改的标准"


def test_revise_rejects_terminal(tmp_path: Path) -> None:
    """终态任务不接受改要求。"""
    project_dir = _project(tmp_path)
    task = _assigned(tmp_path)
    store = _store(tmp_path)
    store.transition(project_id="p1", task_id=task.id, target=t.CANCELLED, actor_type="human")
    port = _port(tmp_path, project_dir, _dispatcher(tmp_path, project_dir))
    with pytest.raises(Exception, match="已结束"):
        port.revise(task_id=task.id, actor_type="human", reason="改")


def test_revise_immediate_promotes_assigned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """immediate 把记着的 assigned 任务调成立即执行：dispatch_mode 变 now。"""
    project_dir = _project(tmp_path)
    task = _assigned(tmp_path, mode=t.DISPATCH_REMEMBER)
    port = _port(tmp_path, project_dir, _dispatcher(tmp_path, project_dir))
    # promote 会起后台运行，这里打桩避免真的调模型
    import app.scheduler.dispatcher as dm

    monkeypatch.setattr(dm.TaskDispatcher, "promote", lambda self, tid: True)

    out = port.revise(
        task_id=task.id, actor_type="human", immediate=True, reason="改成马上做"
    )
    assert out["dispatch_mode"] == t.DISPATCH_NOW
    assert out["immediate_started"] is True
    assert _store(tmp_path).get("p1", task.id).dispatch_mode == t.DISPATCH_NOW


def test_list_for_role_only_subtree(tmp_path: Path) -> None:
    """看自己任务只返回自己/子树下的，不泄漏别人的。"""
    project_dir = _project(tmp_path)
    store = _store(tmp_path)
    writer = store.create(
        project_id="p1", title="我的任务", acceptance_criteria="x",
        assignee_role_id="writer", dispatch_mode=t.DISPATCH_REMEMBER,
    )
    store.create(
        project_id="p1", title="别人的任务", acceptance_criteria="x",
        assignee_role_id="outsider", dispatch_mode=t.DISPATCH_REMEMBER,
    )
    port = _port(tmp_path, project_dir, _dispatcher(tmp_path, project_dir))

    out = port.list_for_role("writer")
    ids = [item["id"] for item in out]
    assert writer.id in ids
    assert all(item["assignee_role_id"] == "writer" for item in out)


def test_promote_inserts_at_head(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """promote 把任务插到角色队首，不抢占正在跑的那条。"""
    import threading

    import app.scheduler.dispatcher as dm

    monkeypatch.setattr(dm.model_config, "resolve", lambda *a, **k: object())
    project_dir = _project(tmp_path)
    dispatcher = _dispatcher(tmp_path, project_dir)
    task = _assigned(tmp_path, mode=t.DISPATCH_NOW)  # 第一条插队立即起跑

    started: list[str] = []
    release = threading.Event()

    from test_dispatcher import _Submitted  # type: ignore[import-not-found]

    def fake_run(model, *, task, **kwargs):
        started.append(task.id)
        release.wait(5)  # 每条都停住，方便观察队列顺序
        return _Submitted()

    monkeypatch.setattr(dm.executor, "run_task", fake_run)
    assert dispatcher.dispatch(task) is True  # 第一条立刻跑，占住 writer 槽
    deadline = time.time() + 5
    while len(started) < 1 and time.time() < deadline:
        time.sleep(0.02)

    # 两条排队任务：先 queued 排队尾，再 promote 插队首
    second = _assigned(tmp_path, mode=t.DISPATCH_QUEUED)
    third = _assigned(tmp_path, mode=t.DISPATCH_QUEUED)
    dispatcher.dispatch(second)
    dispatcher.dispatch(third)
    assert dispatcher.promote(third.id) is False  # 角色忙，插队首但不抢占

    release.set()
    deadline = time.time() + 8
    while len(started) < 3 and time.time() < deadline:
        time.sleep(0.02)
    # promote 插队首：third 先于 second 接上；promote 不抢占，task 仍是第一条
    assert started[0] == task.id
    assert started[1] == third.id
    assert started[2] == second.id
