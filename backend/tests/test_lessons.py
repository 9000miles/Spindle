"""阶段3经验回流测试：候选提交、存储、审核三去向、事件留痕。

模型调用在 memory_update.run_memory_update 上打桩，测编排与写入，不联网。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domain.lesson import (
    TARGET_DISCARD,
    TARGET_PROJECT_LESSON,
    TARGET_ROLE_MEMORY,
)
from app.orchestrator.lessons import LessonService, LessonServiceError
from app.runtime import executor, memory_update
from app.scheduler.dispatcher import TaskDispatcher
from app.storage.events import EventStore
from app.storage.lessons import LessonStore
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


def _candidate(store: LessonStore, content: str = "长任务先读边界") -> str:
    item = store.add_candidate(
        project_id="p1", task_id="task_1", run_id="run_1", role_id="writer", content=content
    )
    return item.id


def _service(tmp_path: Path, project_dir: Path, publish=None) -> LessonService:
    return LessonService(
        lessons=LessonStore(tmp_path / "state.db"),
        events=EventStore(tmp_path / "state.db"),
        home=tmp_path / "home",
        project_id="p1",
        project_dir=project_dir,
        publish=publish,
    )


def test_store_add_and_list(tmp_path: Path) -> None:
    store = LessonStore(tmp_path / "state.db")
    cid = _candidate(store)
    items = store.list_candidates(project_id="p1")
    assert len(items) == 1
    assert items[0]["id"] == cid
    assert items[0]["status"] == "proposed"
    assert items[0]["role_id"] == "writer"


def test_candidate_empty_content_rejected(tmp_path: Path) -> None:
    store = LessonStore(tmp_path / "state.db")
    with pytest.raises(ValueError):
        _candidate(store, "   ")


def test_decide_discard_writes_events(tmp_path: Path) -> None:
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir)
    cid = _candidate(LessonStore(tmp_path / "state.db"))

    result = service.decide(cid, target=TARGET_DISCARD, reason="内容太泛，不值得沉淀")

    assert result["status"] == "discarded"
    events = EventStore(tmp_path / "state.db").after("p1", 0)
    types = [e["type"] for e in events]
    assert "lesson.decided" in types
    assert "lesson.discarded" in types


def test_decide_project_lesson_appends_file(tmp_path: Path) -> None:
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir)
    cid = _candidate(LessonStore(tmp_path / "state.db"), "长任务先读边界再动手")
    lessons_file = project_dir / ".spindle" / "lessons.md"
    lessons_file.write_text("# 项目教训\n\n- 已有教训\n", encoding="utf-8")

    result = service.decide(cid, target=TARGET_PROJECT_LESSON, reason="适用于后续所有文档任务")

    assert result["status"] == "recorded"
    text = lessons_file.read_text(encoding="utf-8")
    assert "已有教训" in text
    assert "长任务先读边界再动手" in text


def test_decide_role_memory_calls_memory_update(tmp_path: Path, monkeypatch) -> None:
    from app.models import config as model_config

    project_dir = _project(tmp_path)
    calls: list[tuple[str, str]] = []

    def fake_update(model, *, project_dir, role_id, content, reason, on_event=None):
        calls.append((role_id, content))
        return "已记录"

    monkeypatch.setattr(memory_update, "run_memory_update", fake_update)
    monkeypatch.setattr(model_config, "resolve", lambda *a, **k: object())
    service = _service(tmp_path, project_dir)
    cid = _candidate(LessonStore(tmp_path / "state.db"), "先确认写边界")

    result = service.decide(cid, target=TARGET_ROLE_MEMORY, reason="该角色下次能用上")

    assert result["status"] == "recorded"
    assert calls == [("writer", "先确认写边界")]
    event = [e for e in EventStore(tmp_path / "state.db").after("p1", 0) if e["type"] == "lesson.recorded"]
    assert event[0]["payload"]["applied_run_id"]


def test_double_decision_rejected(tmp_path: Path, monkeypatch) -> None:
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir)
    cid = _candidate(LessonStore(tmp_path / "state.db"))

    service.decide(cid, target=TARGET_DISCARD, reason="不用")
    with pytest.raises(LessonServiceError):
        service.decide(cid, target=TARGET_DISCARD, reason="再审一次")


def test_project_lesson_write_failure_keeps_proposed_and_retryable(
    tmp_path: Path, monkeypatch
) -> None:
    """写文件失败：决策不落库、候选仍 proposed，随后重审能成功。"""
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir)
    store = LessonStore(tmp_path / "state.db")
    cid = _candidate(store, "写边界先确认")

    from app.orchestrator import lessons as orch

    def boom(self, content, reason):
        raise OSError("磁盘写入失败")

    monkeypatch.setattr(orch.LessonService, "_append_project_lesson", boom)
    with pytest.raises(LessonServiceError):
        service.decide(cid, target=TARGET_PROJECT_LESSON, reason="先读边界")

    assert store.get_candidate(cid)["status"] == "proposed"
    assert store.list_candidates(project_id="p1")[0]["decision"] is None
    # 失败事件留给人工看见，且没有 recorded/decided 事件伪造成功
    types = [e["type"] for e in EventStore(tmp_path / "state.db").after("p1", 0)]
    assert "lesson.failed" in types
    assert "lesson.decided" not in types

    monkeypatch.setattr(orch.LessonService, "_append_project_lesson", lambda self, c, r: None)
    result = service.decide(cid, target=TARGET_PROJECT_LESSON, reason="重试成功")
    assert result["status"] == "recorded"
    assert store.list_candidates(project_id="p1")[0]["decision"]["target"] == TARGET_PROJECT_LESSON


def test_role_memory_failure_keeps_proposed_and_retryable(
    tmp_path: Path, monkeypatch
) -> None:
    """模型失败：决策不落库、候选仍 proposed，随后重审能成功。"""
    from app.models import config as model_config

    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir)
    store = LessonStore(tmp_path / "state.db")
    cid = _candidate(store, "先确认写边界")

    def fail_update(model, *, project_dir, role_id, content, reason, on_event=None):
        raise RuntimeError("模型不可用")

    monkeypatch.setattr(memory_update, "run_memory_update", fail_update)
    monkeypatch.setattr(model_config, "resolve", lambda *a, **k: object())
    with pytest.raises(LessonServiceError):
        service.decide(cid, target=TARGET_ROLE_MEMORY, reason="该角色下次能用上")

    assert store.get_candidate(cid)["status"] == "proposed"
    assert store.list_candidates(project_id="p1")[0]["decision"] is None

    def ok_update(model, *, project_dir, role_id, content, reason, on_event=None):
        return "已记录"

    monkeypatch.setattr(memory_update, "run_memory_update", ok_update)
    result = service.decide(cid, target=TARGET_ROLE_MEMORY, reason="重试")
    assert result["status"] == "recorded"
    assert store.list_candidates(project_id="p1")[0]["decision"]["applied_run_id"]


def test_submit_result_exposes_lessons(tmp_path: Path) -> None:
    """submit_result 工具把 lessons 带进 TaskRun；不经过模型也能断言契约。"""
    tool = executor.make_submit_tool()
    result = tool.invoke({"summary": "干完了", "lessons": ["经验一", "经验二"]})
    assert "已提交" in result
    # TaskRun 字段必须存在，字段契约由 run_task 内部填充
    assert "lesson_candidates" in executor.TaskRun.__dataclass_fields__


def test_dispatcher_persists_candidates(tmp_path: Path, monkeypatch) -> None:
    """dispatcher 在提交后逐条落库并记 lesson.proposed 事件。"""
    from app.domain import task as t

    project_dir = _project(tmp_path)
    store = TaskStore(tmp_path / "state.db")
    task = store.create(
        project_id="p1", title="写文档", acceptance_criteria="有 README",
        assignee_role_id="writer", reviewer_role_id="commander",
    )
    task = store.transition(project_id="p1", task_id=task.id, target=t.ASSIGNED, actor_type="system")

    from app.models import config as model_config

    turn = executor.TaskRun(submitted=True, summary="干完了", lesson_candidates=["经验一", "经验二"])
    monkeypatch.setattr(executor, "run_task", lambda *a, **k: turn)
    monkeypatch.setattr(model_config, "resolve", lambda *a, **k: object())

    published: list[tuple[str, dict]] = []
    dispatcher = TaskDispatcher(
        tasks=store,
        locks=PathLocks(tmp_path / "state.db"),
        events=EventStore(tmp_path / "state.db"),
        home=tmp_path / "home",
        project_id="p1",
        project_dir=project_dir,
        publish=lambda pid, kind, run_id, payload: published.append((kind, payload)),
        lessons=LessonStore(tmp_path / "state.db"),
    )
    assert dispatcher.dispatch(task) is True
    # 起运行是后台线程，等 _run 跑完再断言（用事件出现作为完成信号）
    import time
    for _ in range(100):
        events = EventStore(tmp_path / "state.db").after("p1", 0)
        if any(e["type"] == "task.submitted" for e in events):
            break
        time.sleep(0.05)

    items = LessonStore(tmp_path / "state.db").list_candidates(project_id="p1")
    assert len(items) == 2
    proposed = [e for e in published if e[0] == "lesson.proposed"]
    assert len(proposed) == 2
