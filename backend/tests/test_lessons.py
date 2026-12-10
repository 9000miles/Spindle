"""阶段3经验回流测试：候选提交、存储、审核三去向、事件留痕。

角色记忆写入已改走经验处置提案；这里的 decide 仍用注入的 memory_update_port
打桩测旧编排逻辑（留档接口），新链路在 test_lesson_disposal_proposal.py 覆盖。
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
from app.runtime import executor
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


_UNSET = object()


def _service(
    tmp_path: Path,
    project_dir: Path,
    publish=None,
    port=_UNSET,
) -> LessonService:
    """port 默认打桩；显式传 None 表示不注入，测旧接口无端口报错。"""
    if port is _UNSET:
        port = lambda *, role_id, content, reason: "run_test"
    return LessonService(
        lessons=LessonStore(tmp_path / "state.db"),
        events=EventStore(tmp_path / "state.db"),
        home=tmp_path / "home",
        project_id="p1",
        project_dir=project_dir,
        publish=publish,
        memory_update_port=port,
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


def test_decide_role_memory_calls_port(tmp_path: Path) -> None:
    project_dir = _project(tmp_path)
    calls: list[tuple[str, str]] = []

    def fake_port(*, role_id, content, reason):
        calls.append((role_id, content))
        return "run_test"

    service = _service(tmp_path, project_dir, port=fake_port)
    cid = _candidate(LessonStore(tmp_path / "state.db"), "先确认写边界")

    result = service.decide(cid, target=TARGET_ROLE_MEMORY, reason="该角色下次能用上")

    assert result["status"] == "recorded"
    assert calls == [("writer", "先确认写边界")]
    event = [e for e in EventStore(tmp_path / "state.db").after("p1", 0) if e["type"] == "lesson.recorded"]
    assert event[0]["payload"]["applied_run_id"] == "run_test"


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


def test_role_memory_failure_keeps_proposed_and_retryable(tmp_path: Path) -> None:
    """端口失败：决策不落库、候选仍 proposed，随后重审能成功。"""
    project_dir = _project(tmp_path)
    store = LessonStore(tmp_path / "state.db")
    cid = _candidate(store, "先确认写边界")
    calls: list[int] = []

    def flaky_port(*, role_id, content, reason):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("端口不可用")
        return "run_retry"

    service = _service(tmp_path, project_dir, port=flaky_port)
    with pytest.raises(LessonServiceError):
        service.decide(cid, target=TARGET_ROLE_MEMORY, reason="该角色下次能用上")

    assert store.get_candidate(cid)["status"] == "proposed"
    assert store.list_candidates(project_id="p1")[0]["decision"] is None

    result = service.decide(cid, target=TARGET_ROLE_MEMORY, reason="重试")
    assert result["status"] == "recorded"
    assert store.list_candidates(project_id="p1")[0]["decision"]["applied_run_id"] == "run_retry"


def test_submit_result_exposes_lessons(tmp_path: Path) -> None:
    """submit_result 工具把 lessons 带进 TaskRun；不经过模型也能断言契约。"""
    tool = executor.make_submit_tool()
    result = tool.invoke({"summary": "干完了", "lessons": ["经验一", "经验二"]})
    assert "已提交" in result
    # TaskRun 字段必须存在，字段契约由 run_task 内部填充
    assert "lesson_candidates" in executor.TaskRun.__dataclass_fields__


def test_dispatcher_persists_candidates(tmp_path: Path) -> None:
    """dispatcher 在提交后逐条落库并记 lesson.proposed 事件。"""
    from app.domain import task as t

    project_dir = _project(tmp_path)
    store = TaskStore(tmp_path / "state.db")
    task = store.create(
        project_id="p1", title="写文档", acceptance_criteria="有 README",
        assignee_role_id="writer", reviewer_role_id="commander",
    )
    task = store.transition(project_id="p1", task_id=task.id, target=t.ASSIGNED, actor_type="system")

    turn = executor.TaskRun(submitted=True, summary="干完了", lesson_candidates=["经验一", "经验二"])

    published: list[tuple[str, dict]] = []
    dispatcher = TaskDispatcher(
        tasks=store,
        locks=PathLocks(tmp_path / "state.db"),
        events=EventStore(tmp_path / "state.db"),
        home=tmp_path / "home",
        project_id="p1",
        project_dir=project_dir,
        publish=lambda pid, kind, run_id, payload: published.append((kind, payload)),
        role_runner=lambda **_k: turn,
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


def test_role_memory_without_port_raises_clear_error(tmp_path: Path) -> None:
    """记忆更新任务链移除后，旧 decide 接口未注入 port 时明确报错。"""
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir, port=None)
    store_lessons = LessonStore(tmp_path / "state.db")
    cid = _candidate(store_lessons, "先确认写边界")

    with pytest.raises(LessonServiceError, match="经验处置提案"):
        service.decide(cid, target=TARGET_ROLE_MEMORY, reason="该角色下次能用上")

    assert store_lessons.get_candidate(cid)["status"] == "proposed"
    assert store_lessons.list_candidates(project_id="p1")[0]["decision"] is None


def test_memory_update_port_failure_keeps_candidate_proposed(tmp_path: Path) -> None:
    """注入的 port 失败：决策不落库、候选仍 proposed，随后重审能成功。"""
    project_dir = _project(tmp_path)
    store_lessons = LessonStore(tmp_path / "state.db")
    cid = _candidate(store_lessons, "先确认写边界")
    calls: list[int] = []

    def flaky_port(*, role_id, content, reason):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("端口不可用")
        return "run_retry"

    service = _service(tmp_path, project_dir, port=flaky_port)
    with pytest.raises(LessonServiceError):
        service.decide(cid, target=TARGET_ROLE_MEMORY, reason="该角色下次能用上")

    assert store_lessons.get_candidate(cid)["status"] == "proposed"
    assert store_lessons.list_candidates(project_id="p1")[0]["decision"] is None

    result = service.decide(cid, target=TARGET_ROLE_MEMORY, reason="重试")
    assert result["status"] == "recorded"
    assert store_lessons.list_candidates(project_id="p1")[0]["decision"]["applied_run_id"] == "run_retry"
