"""任务状态机与仓储测试：非法迁移必须报错，状态与事件必须同事务落库。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.db import init_db
from app.domain import task as t
from app.storage.events import EventStore
from app.storage.tasks import TaskStore


def _store(tmp_path: Path) -> TaskStore:
    return TaskStore(tmp_path / "state.db")


def _new(tmp_path: Path, *, title: str = "写文档", criteria: str = "有 README") -> t.Task:
    return _store(tmp_path).create(
        project_id="p1", title=title, acceptance_criteria=criteria, assignee_role_id="dev"
    )


def test_create_starts_in_created(tmp_path: Path) -> None:
    task = _new(tmp_path)
    assert task.state == t.CREATED
    assert task.id.startswith("task_")
    assert task.attempt == 1


def test_dispatch_text_round_trips(tmp_path: Path) -> None:
    """派单原文要原样落库，任务详情给用户看的是它而不是工具调用 JSON。"""
    task = _store(tmp_path).create(
        project_id="p1",
        title="写文档",
        acceptance_criteria="有 README",
        dispatch_text="请为项目写一份 README，说明用途与安装步骤。",
    )
    assert _store(tmp_path).get("p1", task.id).dispatch_text == (
        "请为项目写一份 README，说明用途与安装步骤。"
    )


def test_count_only_counts_requested_project(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.create(project_id="p1", title="a", acceptance_criteria="x")
    store.create(project_id="p1", title="b", acceptance_criteria="x")
    store.create(project_id="p2", title="c", acceptance_criteria="x")
    assert store.count("p1") == 2
    assert store.count("p2") == 1


def test_title_and_criteria_are_required(tmp_path: Path) -> None:
    store = _store(tmp_path)
    with pytest.raises(t.TaskError):
        store.create(project_id="p1", title="  ", acceptance_criteria="x")
    with pytest.raises(t.TaskError):
        store.create(project_id="p1", title="标题", acceptance_criteria=" ")


def test_legal_transition_writes_event(tmp_path: Path) -> None:
    """状态变更与事件必须一起落库，否则事件流重建不出真实状态。"""
    task = _new(tmp_path)
    moved = _store(tmp_path).transition(
        project_id="p1", task_id=task.id, target=t.ASSIGNED, actor_type="commander", reason="指派"
    )
    assert moved.state == t.ASSIGNED
    events = EventStore(tmp_path / "state.db").after("p1", 0)
    assert events[-1]["type"] == "task.state_changed"
    assert events[-1]["task_id"] == task.id
    payload = events[-1]["payload"]
    assert payload["from"] == t.CREATED and payload["to"] == t.ASSIGNED
    # 事件带全迁移后的状态字段，光看事件流就能重建任务。
    assert payload["summary"] == ""
    assert payload["artifact_paths"] == []
    assert payload["attempt"] == 1


def test_create_writes_task_created_event(tmp_path: Path) -> None:
    """创建要进事件流：初始定义与创建时间都在，重建才有起点。"""
    store = _store(tmp_path)
    task = store.create(
        project_id="p1", title="写文档", acceptance_criteria="有 README",
        assignee_role_id="dev", dispatch_text="把 README 写了",
    )
    events = EventStore(tmp_path / "state.db").after("p1", 0)
    created = [e for e in events if e["type"] == "task.created"]
    assert len(created) == 1
    assert created[0]["task_id"] == task.id
    assert created[0]["payload"]["title"] == "写文档"
    assert created[0]["payload"]["dispatch_text"] == "把 README 写了"
    assert created[0]["payload"]["created_at"]


def test_illegal_transition_is_rejected(tmp_path: Path) -> None:
    task = _new(tmp_path)
    with pytest.raises(t.IllegalTransition):
        _store(tmp_path).transition(
            project_id="p1", task_id=task.id, target=t.ACCEPTED, actor_type="human"
        )
    assert _store(tmp_path).get("p1", task.id).state == t.CREATED


def test_rework_needs_supervision(tmp_path: Path) -> None:
    """人驳回不能直接返工：必须先复盘。"""
    assert t.REWORK in t.NEEDS_SUPERVISION
    assert t.ASSIGNED in t.NEEDS_SUPERVISION
    assert t.can_transition(t.REVIEWING, t.SUPERVISING)
    assert not t.can_transition(t.REVIEWING, t.REWORK)


def test_full_happy_path(tmp_path: Path) -> None:
    store = _store(tmp_path)
    task = _new(tmp_path)
    for target in (t.ASSIGNED, t.RUNNING, t.SUBMITTED, t.REVIEWING, t.AWAITING_HUMAN, t.ACCEPTED):
        task = store.transition(project_id="p1", task_id=task.id, target=target, actor_type="commander")
    assert task.state == t.ACCEPTED
    assert t.TERMINAL == (t.ACCEPTED, t.CANCELLED, t.ESCALATED)


def test_summary_and_artifacts_are_stored(tmp_path: Path) -> None:
    store = _store(tmp_path)
    task = _new(tmp_path)
    store.transition(project_id="p1", task_id=task.id, target=t.ASSIGNED, actor_type="commander")
    store.transition(project_id="p1", task_id=task.id, target=t.RUNNING, actor_type="system")
    moved = store.transition(
        project_id="p1",
        task_id=task.id,
        target=t.SUBMITTED,
        actor_type="role",
        actor_id="dev",
        summary="写完了 README",
        artifact_paths=["README.md"],
    )
    assert moved.summary == "写完了 README"
    assert moved.artifact_paths == ("README.md",)


def test_dependency_blocks_ready(tmp_path: Path) -> None:
    """依赖没验收通过就不入就绪队列。"""
    store = _store(tmp_path)
    first = _new(tmp_path, title="甲")
    second = _new(tmp_path, title="乙")
    store.transition(project_id="p1", task_id=first.id, target=t.ASSIGNED, actor_type="commander")
    store.transition(project_id="p1", task_id=second.id, target=t.ASSIGNED, actor_type="commander")
    store.add_dependency(
        project_id="p1", task_id=second.id, depends_on_task_id=first.id
    )
    assert store.get("p1", second.id).depends_on == (first.id,)

    assert [item.id for item in store.ready("p1")] == [first.id]
    for target in (t.RUNNING, t.SUBMITTED, t.REVIEWING, t.AWAITING_HUMAN, t.ACCEPTED):
        store.transition(project_id="p1", task_id=first.id, target=target, actor_type="commander")
    assert {item.id for item in store.ready("p1")} == {second.id}


def test_dependency_cycle_is_rejected(tmp_path: Path) -> None:
    store = _store(tmp_path)
    first = _new(tmp_path, title="甲")
    second = _new(tmp_path, title="乙")
    store.add_dependency(
        project_id="p1", task_id=second.id, depends_on_task_id=first.id
    )
    with pytest.raises(t.TaskError):
        store.add_dependency(
            project_id="p1", task_id=first.id, depends_on_task_id=second.id
        )
    with pytest.raises(t.TaskError):
        store.add_dependency(
            project_id="p1", task_id=first.id, depends_on_task_id=first.id
        )


def test_dependency_rejects_missing_or_cross_project(tmp_path: Path) -> None:
    """任务 id 由模型给出，必须校验存在且同项目，否则能跨项目挂边污染 DAG。"""
    store = _store(tmp_path)
    task = _new(tmp_path)
    with pytest.raises(t.TaskError):
        store.add_dependency(
            project_id="p1", task_id=task.id, depends_on_task_id="task_missing"
        )
    other = store.create(
        project_id="p2", title="别的项目", acceptance_criteria="x"
    )
    with pytest.raises(t.TaskError):
        store.add_dependency(
            project_id="p1", task_id=task.id, depends_on_task_id=other.id
        )
    assert store.dependencies(task.id) == []


def test_list_filters_by_state(tmp_path: Path) -> None:
    store = _store(tmp_path)
    task = _new(tmp_path)
    _new(tmp_path, title="另一个")
    store.transition(project_id="p1", task_id=task.id, target=t.ASSIGNED, actor_type="commander")
    assert [item.id for item in store.list("p1", state=t.ASSIGNED)] == [task.id]
    assert len(store.list("p1")) == 2
    assert store.list("p2") == []


def test_missing_task_raises(tmp_path: Path) -> None:
    with pytest.raises(t.TaskError):
        _store(tmp_path).transition(
            project_id="p1", task_id="task_nope", target=t.ASSIGNED, actor_type="commander"
        )


def test_schema_has_task_tables(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "state.db")
    try:
        names = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    finally:
        conn.close()
    assert {"tasks", "task_dependencies", "path_locks"} <= names
