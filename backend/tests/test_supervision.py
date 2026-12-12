"""阶段2复盘返工闭环测试：硬校验、草案、人确认、返工重跑、barrier 等齐放行。

模型调用在 runtime/supervision.draft_review 上打桩，测编排与状态迁移，不联网。
"""

from __future__ import annotations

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


def test_reviewed_events_not_truncated_by_replay_limit(tmp_path: Path) -> None:
    """项目事件超过回放上限后，复盘详情仍要查到该任务全部 supervision.reviewed。"""
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir)
    store = TaskStore(tmp_path / "state.db")
    task = _supervising_task(tmp_path, store)
    events = EventStore(tmp_path / "state.db")
    # 先塞满 500 条无关事件，再写两条本任务的复盘事件。
    for _ in range(505):
        events.append(project_id="p1", type="noise", payload={})
    store.transition(
        project_id="p1", task_id=task.id, target=t.REWORK, actor_type="human",
        reason="r1", supervision=_payload(conclusion="第一次复盘"),
    )
    # rework → running → submitted → reviewing → supervising，再确认第二次。
    for target in (t.RUNNING, t.SUBMITTED, t.REVIEWING, t.SUPERVISING):
        store.transition(project_id="p1", task_id=task.id, target=target, actor_type="system")
    service.confirm(store.get("p1", task.id), _payload(conclusion="第二次复盘"))  # type: ignore[arg-type]
    detail = service.detail(store.get("p1", task.id))  # type: ignore[arg-type]
    assert len(detail["reviewed"]) == 2
    assert {e["payload"]["conclusion"] for e in detail["reviewed"]} == {
        "第一次复盘", "第二次复盘"
    }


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


def test_escalate_moves_dispatcher_to_superior(tmp_path: Path) -> None:
    """升级决定：沿组织树上移一级，改写处理层级并留事件、通知新层级。"""
    project_dir = _project(tmp_path)
    escalated: list[t.Task] = []
    store = TaskStore(tmp_path / "state.db")
    service = SupervisionService(
        tasks=store,
        reviews=ReviewStore(tmp_path / "state.db"),
        events=EventStore(tmp_path / "state.db"),
        home=tmp_path / "home",
        project_id="p1",
        project_dir=project_dir,
        on_escalated=lambda moved: escalated.append(moved),
    )
    # 由 writer 派出的任务，升级应上移到它的上级 commander
    created = store.create(
        project_id="p1", title="写文档", acceptance_criteria="有 README",
        assignee_role_id="writer", reviewer_role_id="commander", dispatched_by="writer",
    )
    task = created
    for target in (t.ASSIGNED, t.RUNNING, t.SUBMITTED, t.REVIEWING, t.SUPERVISING):
        task = store.transition(project_id="p1", task_id=task.id, target=target, actor_type="system")

    moved = service.confirm(task, _payload(decision=DECIDE_ESCALATE))

    assert moved.state == t.ESCALATED
    assert moved.dispatched_by == "commander"  # 已上移到 writer 的上级
    assert len(escalated) == 1
    assert escalated[0].dispatched_by == "commander"
    events = EventStore(tmp_path / "state.db").after("p1", 0)
    redirects = [e for e in events if e["type"] == "task.escalated_to_superior"]
    assert len(redirects) == 1
    assert redirects[0]["payload"] == {"from": "writer", "to": "commander"}


def test_escalate_at_root_does_not_move(tmp_path: Path) -> None:
    """已在组织树根（总指挥）的任务，升级不再上移，也不通知。"""
    project_dir = _project(tmp_path)
    escalated: list[t.Task] = []
    service = SupervisionService(
        tasks=TaskStore(tmp_path / "state.db"),
        reviews=ReviewStore(tmp_path / "state.db"),
        events=EventStore(tmp_path / "state.db"),
        home=tmp_path / "home",
        project_id="p1",
        project_dir=project_dir,
        on_escalated=lambda moved: escalated.append(moved),
    )
    task = _supervising_task(tmp_path)  # 默认 dispatched_by=commander

    moved = service.confirm(task, _payload(decision=DECIDE_ESCALATE))

    assert moved.state == t.ESCALATED
    assert moved.dispatched_by == "commander"
    assert escalated == []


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


def test_draft_passes_short_timeout_to_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """交互式草案生成必须传短超时；不能用普通模型调用的 120 秒把人干晾着。"""
    import app.models.config as model_config

    project_dir = _project(tmp_path)
    monkeypatch.setattr(model_config, "resolve", lambda *a, **k: object())
    seen: dict[str, Any] = {}
    monkeypatch.setattr(
        supervision_runtime,
        "draft_review",
        lambda model, **kw: seen.update(timeout=kw.get("timeout")) or {},
    )
    service = _service(tmp_path, project_dir)
    service.draft(_supervising_task(tmp_path))
    assert seen["timeout"] == 30.0


def test_draft_uses_dispatcher_identity_and_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """草案由派单人视角生成：身份传进去，且用派单人自己的模型解析。"""
    from dataclasses import replace

    import app.models.config as model_config

    project_dir = _project(tmp_path)
    seen: dict[str, Any] = {}
    monkeypatch.setattr(
        model_config, "resolve",
        lambda home, project_model=None, role_model=None: (
            seen.update(role_model=role_model) or object()
        ),
    )
    monkeypatch.setattr(
        supervision_runtime, "draft_review",
        lambda model, **kw: (seen.update(dispatcher=kw.get("dispatcher")) or {}),
    )
    service = _service(tmp_path, project_dir)
    task = replace(_supervising_task(tmp_path), dispatched_by="writer")

    service.draft(task)

    # writer 角色的 title 与 model 都被用于复盘草案
    assert seen["dispatcher"] == "文档工程师"  # ORGANIZATION_YAML 里 writer 的 title
    assert seen["role_model"] == "inherit"  # WRITER_ROLE 未写 model，回落 inherit


def test_supervision_review_validates_decision() -> None:
    """领域模型拒绝未知决定。"""
    with pytest.raises(Exception):
        SupervisionReview(conclusion="x", decision="unknown").validate()


def _dispatcher(
    tmp_path: Path, project_dir: Path, *, events: list[Any] | None = None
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
        role_runner=lambda **_kwargs: _Submitted(),
    )


class _Submitted:
    submitted = True
    summary = "写完了"
    artifact_paths = ["docs/README.md"]
    lesson_candidates: list[Any] = []


def test_dependency_not_accepted_is_deferred(tmp_path: Path) -> None:
    """屏障：依赖任务未验收，下游任务被拦住，不硬闯。"""
    project_dir = _project(tmp_path)
    dispatcher = _dispatcher(tmp_path, project_dir)
    store = TaskStore(tmp_path / "state.db")
    dep = store.create(project_id="p1", title="依赖", acceptance_criteria="x", assignee_role_id="writer")
    store.transition(project_id="p1", task_id=dep.id, target=t.ASSIGNED, actor_type="system")
    task = store.create(project_id="p1", title="下游", acceptance_criteria="y", assignee_role_id="writer")
    store.add_dependency(
        project_id="p1", task_id=task.id, depends_on_task_id=dep.id
    )
    task = store.transition(project_id="p1", task_id=task.id, target=t.ASSIGNED, actor_type="system")

    assert dispatcher.dispatch(task) is False
    events = EventStore(tmp_path / "state.db").after("p1", 0)
    assert any(e["type"] == "barrier.waiting" and e["task_id"] == task.id for e in events)


def test_dependency_release_ready_starts_downstream(tmp_path: Path) -> None:
    """端到端：下游先被屏障拦住，上游 accept 触发 release_ready 后下游真起跑。

    跑角色走注入的假 role_runner；accept 走真实 ReviewService，确认放行链不是空转。
    """
    from app.orchestrator.review import ReviewService

    project_dir = _project(tmp_path)
    started: list[str] = []

    def fake_runner(**kwargs: Any) -> _Submitted:
        task = kwargs["task"]
        started.append(task.id)
        return _Submitted()

    dispatcher = TaskDispatcher(
        tasks=TaskStore(tmp_path / "state.db"),
        locks=PathLocks(tmp_path / "state.db"),
        events=EventStore(tmp_path / "state.db"),
        home=tmp_path / "home",
        project_id="p1",
        project_dir=project_dir,
        publish=lambda *_a: None,
        role_runner=fake_runner,
    )
    store = TaskStore(tmp_path / "state.db")
    upstream = store.create(
        project_id="p1", title="上游", acceptance_criteria="x", assignee_role_id="writer",
        reviewer_role_id="commander",
    )
    upstream = store.transition(
        project_id="p1", task_id=upstream.id, target=t.ASSIGNED, actor_type="system"
    )
    downstream = store.create(
        project_id="p1", title="下游", acceptance_criteria="y", assignee_role_id="writer",
        reviewer_role_id="commander",
    )
    store.add_dependency(
        project_id="p1", task_id=downstream.id, depends_on_task_id=upstream.id
    )
    downstream = store.transition(
        project_id="p1", task_id=downstream.id, target=t.ASSIGNED, actor_type="system"
    )

    assert dispatcher.dispatch(downstream) is False  # 依赖未齐，落 barrier.waiting
    assert dispatcher.dispatch(upstream) is True
    # 等上游后台线程真正跑完并提交（SUBMITTED），避免手动迁移和线程抢状态。
    deadline = time.monotonic() + 3
    while (
        store.get("p1", upstream.id).state != t.SUBMITTED or dispatcher.current_runs()
    ) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert upstream.id in started
    assert store.get("p1", upstream.id).state == t.SUBMITTED
    assert downstream.id not in started

    review = ReviewService(
        tasks=store,
        reviews=ReviewStore(tmp_path / "state.db"),
        events=EventStore(tmp_path / "state.db"),
        home=tmp_path / "home",
        project_id="p1",
        project_dir=project_dir,
        publish=lambda *_a: None,
        on_settled=dispatcher.release_ready,
    )
    for target in (t.REVIEWING, t.AWAITING_HUMAN):
        store.transition(
            project_id="p1", task_id=upstream.id, target=target, actor_type="system"
        )
    review.accept(store.get("p1", upstream.id))  # 触发 release_ready

    deadline = time.monotonic() + 3
    while downstream.id not in started and time.monotonic() < deadline:
        time.sleep(0.02)
    assert downstream.id in started  # 下游真起跑，不只是状态变了


