"""阶段2复盘返工闭环测试：硬校验、草案、人确认、返工重跑、barrier 等齐放行。

模型调用在 runtime/supervision.draft_review 上打桩，测编排与状态迁移，不联网。
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest

from app.domain import task as t
from app.domain.supervision import DECIDE_ESCALATE, DECIDE_REWORK, SupervisionReview
from app.orchestrator.supervision import SupervisionService, SupervisionServiceError
from app.runtime import supervision as supervision_runtime
from app.scheduler.dispatcher import TaskDispatcher
from app.storage.events import EventStore
from app.storage.locks import PathLocks
from app.storage.reviews import ReviewStore
from app.storage.tasks import TaskStore, TaskError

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


def _supervising_task(
    tmp_path: Path, store: TaskStore | None = None
) -> t.Task:
    store = store or TaskStore(tmp_path / "state.db")
    task = store.create(
        project_id="p1", title="写文档", acceptance_criteria="有 README",
        assignee_role_id="writer", reviewer_role_id="commander",
    )
    for target in (t.ASSIGNED, t.RUNNING, t.SUBMITTED, t.REVIEWING, t.SUPERVISING):
        task = store.transition(project_id="p1", task_id=task.id, target=target, actor_type="system")
    return task


def _service(
    tmp_path: Path, project_dir: Path, *, decided: list[t.Task] | None = None
) -> SupervisionService:
    return SupervisionService(
        tasks=TaskStore(tmp_path / "state.db"),
        reviews=ReviewStore(tmp_path / "state.db"),
        events=EventStore(tmp_path / "state.db"),
        home=tmp_path / "home",
        project_id="p1",
        project_dir=project_dir,
        on_decided=lambda moved: decided.append(moved) if decided is not None else None,
    )


def _payload(**overrides: Any) -> dict[str, Any]:
    base = {
        "task_definition": "目标清楚",
        "assignment": "人选合适",
        "support": "支持到位",
        "organization": "组织无需调整",
        "conclusion": "需求理解偏差，返工补齐",
        "decision": DECIDE_REWORK,
    }
    base.update(overrides)
    return base


def test_leave_supervising_without_review_is_rejected(tmp_path: Path) -> None:
    """硬校验：没有 supervision 结论，绝不能从 supervising 进入 rework。"""
    task = _supervising_task(tmp_path)
    store = TaskStore(tmp_path / "state.db")
    with pytest.raises(TaskError):
        store.transition(project_id="p1", task_id=task.id, target=t.REWORK, actor_type="human")
    assert store.get("p1", task.id).state == t.SUPERVISING  # type: ignore[union-attr]


def test_confirm_writes_review_and_moves_to_rework(tmp_path: Path) -> None:
    """人确认复盘：supervising → rework，复盘事件与状态迁移同事务落库。"""
    project_dir = _project(tmp_path)
    decided: list[t.Task] = []
    service = _service(tmp_path, project_dir, decided=decided)
    task = _supervising_task(tmp_path)

    moved = service.confirm(task, _payload())

    assert moved.state == t.REWORK
    assert len(decided) == 1
    events = EventStore(tmp_path / "state.db").after("p1", 0)
    reviewed = [e for e in events if e["type"] == "supervision.reviewed"]
    assert len(reviewed) == 1
    assert reviewed[0]["payload"]["conclusion"] == "需求理解偏差，返工补齐"
    assert reviewed[0]["payload"]["decision"] == DECIDE_REWORK


def test_escalate_requires_no_auto_restart(tmp_path: Path) -> None:
    """上报决定：进入 escalated，不自动重新调度。"""
    project_dir = _project(tmp_path)
    decided: list[t.Task] = []
    service = _service(tmp_path, project_dir, decided=decided)
    task = _supervising_task(tmp_path)

    moved = service.confirm(task, _payload(decision=DECIDE_ESCALATE))

    assert moved.state == t.ESCALATED
    assert decided == []


def test_confirm_rejects_missing_conclusion(tmp_path: Path) -> None:
    """空结论不能确认，防止走过场复盘。"""
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir)
    task = _supervising_task(tmp_path)
    with pytest.raises(SupervisionServiceError):
        service.confirm(task, _payload(conclusion="  "))


def test_confirm_rejects_non_supervising_task(tmp_path: Path) -> None:
    """非复盘状态不能确认复盘。"""
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir)
    store = TaskStore(tmp_path / "state.db")
    task = store.create(
        project_id="p1", title="x", acceptance_criteria="y", assignee_role_id="writer"
    )
    store.transition(project_id="p1", task_id=task.id, target=t.ASSIGNED, actor_type="system")
    with pytest.raises(SupervisionServiceError):
        service.confirm(task, _payload())


def test_draft_uses_patchable_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """草案来自总指挥模型调用，人可编辑后再确认。"""
    import app.models.config as model_config

    project_dir = _project(tmp_path)
    monkeypatch.setattr(model_config, "resolve", lambda *a, **k: object())
    monkeypatch.setattr(
        supervision_runtime,
        "draft_review",
        lambda *a, **k: {
            "task_definition": "目标清楚", "assignment": "人选合适",
            "support": "支持到位", "organization": "组织无需调整",
            "conclusion": "建议返工", "decision": DECIDE_REWORK,
        },
    )
    service = _service(tmp_path, project_dir)
    task = _supervising_task(tmp_path)
    draft = service.draft(task)
    assert draft["conclusion"] == "建议返工"
    assert draft["decision"] == DECIDE_REWORK


def test_supervision_review_validates_decision() -> None:
    """领域模型拒绝未知决定。"""
    with pytest.raises(Exception):
        SupervisionReview(conclusion="x", decision="unknown").validate()


def _dispatcher(
    tmp_path: Path, project_dir: Path, *, max_parallel: int = 4, events: list[Any] | None = None
) -> TaskDispatcher:
    published = events if events is not None else []
    return TaskDispatcher(
        tasks=TaskStore(tmp_path / "state.db"),
        locks=PathLocks(tmp_path / "state.db"),
        events=EventStore(tmp_path / "state.db"),
        home=tmp_path / "home",
        project_id="p1",
        project_dir=project_dir,
        publish=lambda pid, kind, run_id, payload: published.append((kind, payload)),
        max_parallel_runs=max_parallel,
    )


class _Submitted:
    submitted = True
    summary = "写完了"
    artifact_paths = ["docs/README.md"]


def test_dependency_not_accepted_is_deferred(tmp_path: Path) -> None:
    """屏障：依赖任务未验收，下游任务被拦住，不硬闯。"""
    project_dir = _project(tmp_path)
    dispatcher = _dispatcher(tmp_path, project_dir)
    store = TaskStore(tmp_path / "state.db")
    dep = store.create(project_id="p1", title="依赖", acceptance_criteria="x", assignee_role_id="writer")
    store.transition(project_id="p1", task_id=dep.id, target=t.ASSIGNED, actor_type="system")
    task = store.create(project_id="p1", title="下游", acceptance_criteria="y", assignee_role_id="writer")
    store.add_dependency(task_id=task.id, depends_on_task_id=dep.id)
    task = store.transition(project_id="p1", task_id=task.id, target=t.ASSIGNED, actor_type="system")

    assert dispatcher.dispatch(task) is False
    events = EventStore(tmp_path / "state.db").after("p1", 0)
    assert any(e["type"] == "barrier.waiting" and e["task_id"] == task.id for e in events)


def test_max_parallel_runs_caps_active_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """并发上限：同时运行的任务数不超过 max_parallel_runs。"""
    import app.scheduler.dispatcher as dispatcher_module

    monkeypatch.setattr(dispatcher_module.model_config, "resolve", lambda *a, **k: object())
    entered = threading.Event()
    gate = threading.Event()

    class _Slow:
        submitted = True
        summary = "done"
        artifact_paths: list[str] = []

        def run(self, *a: Any, **k: Any) -> _Slow:
            entered.set()
            gate.wait(timeout=5)
            return self

    monkeypatch.setattr(dispatcher_module.executor, "run_task", _Slow().run)

    project_dir = _project(tmp_path)
    dispatcher = _dispatcher(tmp_path, project_dir, max_parallel=1)
    store = TaskStore(tmp_path / "state.db")
    first = store.create(project_id="p1", title="1", acceptance_criteria="x", assignee_role_id="writer")
    first = store.transition(project_id="p1", task_id=first.id, target=t.ASSIGNED, actor_type="system")
    second = store.create(project_id="p1", title="2", acceptance_criteria="x", assignee_role_id="writer")
    second = store.transition(project_id="p1", task_id=second.id, target=t.ASSIGNED, actor_type="system")

    assert dispatcher.dispatch(first) is True
    assert entered.wait(timeout=5)
    assert dispatcher.dispatch(second) is False  # 并发已满，被拦住
    assert set(dispatcher.current_runs()) == {first.id}

    gate.set()
    deadline = time.time() + 5
    while time.time() < deadline and dispatcher.current_runs():
        time.sleep(0.02)
    assert dispatcher.current_runs() == {}
