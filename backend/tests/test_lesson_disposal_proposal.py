"""经验处置提案链路测试：多提案共存、确定性追加落盘、编辑后审批、调度端口与 API 契约。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.bootstrap.schema import MEMORY_FILE
from app.core.config import Settings
from app.domain.lesson import TARGET_DISCARD, TARGET_PROJECT_LESSON, TARGET_ROLE_MEMORY
from app.domain.proposal import (
    STATUS_APPLIED,
    STATUS_PENDING,
    TYPE_LESSON_DISPOSAL,
    LessonEntry,
    ProposalError,
)
from app.domain.task import ASSIGNED
from app.main import create_app
from app.orchestrator.lesson_disposal import apply_lesson_disposal
from app.orchestrator.proposals import ProposalService
from app.runtime import executor
from app.scheduler.dispatcher import TaskDispatcher
from app.storage.events import EventStore
from app.storage.lessons import LessonStore
from app.storage.locks import PathLocks
from app.storage.proposals import ProposalStore
from app.storage.tasks import TaskStore

from test_bootstrap import (  # type: ignore[import-not-found]
    COMMANDER_ROLE,
    ORGANIZATION_YAML,
    PROJECT_YAML,
    WRITER_ROLE,
)


def _project(tmp_path: Path) -> Path:
    """建一个框架完整的最小项目，让 apply 的备份路径与调度器加载都能跑通。"""
    spindle = tmp_path / ".spindle"
    (spindle / "roles" / "commander").mkdir(parents=True)
    (spindle / "roles" / "writer").mkdir(parents=True)
    (spindle / "project.yaml").write_text(PROJECT_YAML, encoding="utf-8")
    (spindle / "organization.yaml").write_text(ORGANIZATION_YAML, encoding="utf-8")
    (spindle / "roles" / "commander" / "role.yaml").write_text(COMMANDER_ROLE, encoding="utf-8")
    (spindle / "roles" / "writer" / "role.yaml").write_text(WRITER_ROLE, encoding="utf-8")
    return tmp_path


def _entry(
    *,
    text: str = "经验内容",
    target: str = TARGET_ROLE_MEMORY,
    role_id: str = "writer",
    candidate_id: str = "cand_1",
    task_id: str = "task_1",
) -> dict:
    return {
        "candidate_id": candidate_id,
        "role_id": role_id,
        "task_id": task_id,
        "target": target,
        "text": text,
    }


def _typed_entry(**kwargs) -> LessonEntry:
    return LessonEntry(**_entry(**kwargs))


# ---- 多提案共存 ----


def test_two_lesson_proposals_coexist(tmp_path: Path) -> None:
    """同项目两份经验处置提案都能建，共存于 pending 列表。"""
    store = ProposalStore(tmp_path / "state.db")
    service = ProposalService(store, tmp_path / "project")
    first = service.create_lesson_disposal("demo", [_entry(candidate_id="c1")], "理由一")
    second = service.create_lesson_disposal("demo", [_entry(candidate_id="c2")], "理由二")

    assert first.id != second.id
    assert first.type == second.type == TYPE_LESSON_DISPOSAL
    pending = store.list_for_project("demo", STATUS_PENDING)
    assert len(pending) == 2
    assert {p.id for p in pending} == {first.id, second.id}


# ---- 确定性落盘 ----


def test_apply_appends_preserves_existing_and_skips_dup_and_discard(tmp_path: Path) -> None:
    """原内容保留、新条目追加、已存在的 text 跳过、discard 不碰文件。"""
    project_dir = _project(tmp_path)
    memory = project_dir / ".spindle" / "roles" / "writer" / MEMORY_FILE
    memory.write_text("# 角色记忆\n\n- 已有记忆\n", encoding="utf-8")
    lessons_file = project_dir / ".spindle" / "lessons.md"
    lessons_file.write_text("# 项目教训\n\n- 旧教训\n", encoding="utf-8")

    written = apply_lesson_disposal(
        project_dir,
        (
            _typed_entry(text="新经验一", candidate_id="c1"),
            _typed_entry(text="已有记忆", candidate_id="c2"),
            _typed_entry(text="教训二", target=TARGET_PROJECT_LESSON, candidate_id="c3"),
            _typed_entry(text="丢弃的经验", target=TARGET_DISCARD, candidate_id="c4"),
        ),
    )

    assert ".spindle/roles/writer/MEMORY.md" in written
    assert ".spindle/lessons.md" in written
    memory_text = memory.read_text(encoding="utf-8")
    assert "已有记忆" in memory_text and "新经验一" in memory_text
    assert memory_text.count("- 已有记忆") == 1
    assert "丢弃的经验" not in memory_text
    lessons_text = lessons_file.read_text(encoding="utf-8")
    assert "旧教训" in lessons_text and "教训二" in lessons_text


def test_apply_same_text_written_once_in_batch(tmp_path: Path) -> None:
    """同一 text 同批出现两次，只写第一个目标。"""
    project_dir = _project(tmp_path)
    written = apply_lesson_disposal(
        project_dir,
        (
            _typed_entry(text="同一条", candidate_id="c1"),
            _typed_entry(text="同一条", target=TARGET_PROJECT_LESSON, candidate_id="c2"),
        ),
    )
    assert written == [".spindle/roles/writer/MEMORY.md"]


def test_apply_rejects_illegal_role_id(tmp_path: Path) -> None:
    """role_id 含上跳或路径分隔符时直接拒绝，不写任何文件。"""
    project_dir = _project(tmp_path)
    with pytest.raises(ProposalError):
        apply_lesson_disposal(
            project_dir, (_typed_entry(role_id="../evil", text="恶意内容"),)
        )
    memory = project_dir / ".spindle" / "roles" / "writer" / MEMORY_FILE
    assert not memory.exists()


def test_apply_without_entries_writes_nothing(tmp_path: Path) -> None:
    """discard-only 提案不触发备份、不落任何文件。"""
    project_dir = _project(tmp_path)
    written = apply_lesson_disposal(
        project_dir, (_typed_entry(target=TARGET_DISCARD, text="不要了"),)
    )
    assert written == []
    assert not (project_dir / ".spindle" / "runtime").exists()


# ---- 编辑后审批 ----


def test_edit_entries_then_approve_uses_edited_text(tmp_path: Path) -> None:
    """人改文字后 approve 落盘的是改后的原样文本，不是原始候选文本。"""
    project_dir = _project(tmp_path)
    store = ProposalStore(tmp_path / "state.db")
    service = ProposalService(store, project_dir)
    proposal = service.create_lesson_disposal("demo", [_entry(text="原文")], "理由")

    edited = service.edit_entries(proposal.id, [_entry(text="改过的文字")])
    assert edited.entries[0].text == "改过的文字"
    assert edited.edited_at is not None

    applied = service.approve(proposal.id, decided_by="human")
    assert applied.status == STATUS_APPLIED
    memory = (project_dir / ".spindle" / "roles" / "writer" / MEMORY_FILE).read_text(
        encoding="utf-8"
    )
    assert "改过的文字" in memory
    assert "原文" not in memory


def test_cannot_edit_entries_after_decision(tmp_path: Path) -> None:
    """非 pending 提案不能改 entries。"""
    store = ProposalStore(tmp_path / "state.db")
    service = ProposalService(store, tmp_path / "project")
    proposal = service.create_lesson_disposal("demo", [_entry()], "理由")
    service.reject(proposal.id, decided_by="human", reason="不需要")
    with pytest.raises(ProposalError, match="不能编辑"):
        service.edit_entries(proposal.id, [_entry(text="改后")])


# ---- 调度端口 ----


def _dispatcher_with_port(
    tmp_path: Path, project_dir: Path, proposal_port, published: list[str] | None = None
) -> TaskDispatcher:
    store = TaskStore(tmp_path / "state.db")
    task = store.create(
        project_id="p1",
        title="写文档",
        acceptance_criteria="有 README",
        assignee_role_id="writer",
        reviewer_role_id="commander",
    )
    store.transition(
        project_id="p1", task_id=task.id, target=ASSIGNED, actor_type="system"
    )
    turn = executor.TaskRun(
        submitted=True, summary="干完了", lesson_candidates=["经验一", "经验二"]
    )
    published = published if published is not None else []

    def publish_sink(_pid, kind, _run_id, _payload):
        published.append(kind)

    return TaskDispatcher(
        tasks=store,
        locks=PathLocks(tmp_path / "state.db"),
        events=EventStore(tmp_path / "state.db"),
        home=tmp_path / "home",
        project_id="p1",
        project_dir=project_dir,
        publish=publish_sink,
        role_runner=lambda **_k: turn,
        lessons=LessonStore(tmp_path / "state.db"),
        proposal_port=proposal_port,
    )


def test_dispatcher_calls_proposal_port_with_full_entries(tmp_path: Path) -> None:
    """提交经验后端口拿到全量条目：字段正确、reason 带任务标题。"""
    calls: list[tuple[list[dict], str]] = []
    project_dir = _project(tmp_path)
    dispatcher = _dispatcher_with_port(
        tmp_path, project_dir, lambda entries, reason: calls.append((entries, reason))
    )

    assert dispatcher.dispatch(dispatcher._tasks.list("p1")[0]) is True
    _wait_for(lambda: bool(calls))

    assert len(calls) == 1
    entries, reason = calls[0]
    assert len(entries) == 2
    assert {e["text"] for e in entries} == {"经验一", "经验二"}
    assert all(e["role_id"] == "writer" and e["task_id"] for e in entries)
    assert all(e["candidate_id"] for e in entries)
    assert all(e["target"] == TARGET_ROLE_MEMORY for e in entries)
    assert "写文档" in reason


def test_dispatcher_port_failure_does_not_block_submit(tmp_path: Path) -> None:
    """端口失败只记 proposal.failed 事件，任务仍正常提交。"""
    project_dir = _project(tmp_path)

    def boom(_entries: list[dict], _reason: str) -> None:
        raise RuntimeError("提案服务不可用")

    published: list[str] = []
    dispatcher = _dispatcher_with_port(tmp_path, project_dir, boom, published)
    assert dispatcher.dispatch(dispatcher._tasks.list("p1")[0]) is True
    _wait_for(lambda: "proposal.failed" in published)
    # task.submitted 只走 SSE 通知不落 EventStore，因此断言 publish 流
    assert "task.submitted" in published
    types = [e["type"] for e in EventStore(tmp_path / "state.db").after("p1", 0)]
    assert "proposal.failed" in types


def _wait_for(predicate, timeout: float = 5.0) -> None:
    """dispatcher 起后台线程，轮询等信号出现再断言。"""
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("等待 dispatcher 后台线程超时")


# ---- API 契约 ----


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(Settings(home=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1") as api:
        api.post("/api/projects", json={"name": "Demo", "id": "demo"})
        yield api


def test_api_lesson_proposal_endpoints_return_entries(client: TestClient) -> None:
    """建、查、列、改三个新端点都把 entries 按契约字段回给前端。"""
    created = client.post(
        "/api/projects/demo/lesson-proposals",
        json={"entries": [_entry()], "reason": "任务经验处置"},
    )
    assert created.status_code == 201, created.text
    data = created.json()
    assert data["type"] == TYPE_LESSON_DISPOSAL
    assert data["status"] == STATUS_PENDING
    assert data["file_paths"] == []
    assert data["entries"][0] == {
        "candidate_id": "cand_1",
        "role_id": "writer",
        "task_id": "task_1",
        "target": TARGET_ROLE_MEMORY,
        "text": "经验内容",
    }
    proposal_id = data["id"]

    fetched = client.get(f"/api/proposals/{proposal_id}")
    assert fetched.json()["entries"][0]["text"] == "经验内容"
    listing = client.get("/api/projects/demo/proposals").json()["proposals"]
    assert listing[0]["entries"][0]["text"] == "经验内容"

    edited = client.patch(
        f"/api/proposals/{proposal_id}/entries",
        json={"entries": [_entry(text="改后的文字")]},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["entries"][0]["text"] == "改后的文字"
    assert edited.json()["edited_at"] is not None


def test_api_rejects_empty_entries(client: TestClient) -> None:
    """entries 为空时 pydantic 直接挡住。"""
    response = client.post(
        "/api/projects/demo/lesson-proposals",
        json={"entries": [], "reason": "没内容"},
    )
    assert response.status_code == 422
