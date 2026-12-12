"""阶段1人确认闭环测试：检查角色门禁、检查结论、人确认/驳回。

模型调用在 app.runtime.review.run_review 上打桩，测的是编排与状态迁移，不联网。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from app.domain import task as t
from app.domain.review import ReviewResult
from app.orchestrator.review import ReviewError, ReviewService
from app.runtime import review as review_runtime
from app.storage.events import EventStore
from app.storage.reviews import ReviewStore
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
    return tmp_path


def _service(tmp_path: Path, project_dir: Path, published: list) -> ReviewService:
    return ReviewService(
        tasks=TaskStore(tmp_path / "state.db"),
        reviews=ReviewStore(tmp_path / "state.db"),
        events=EventStore(tmp_path / "state.db"),
        home=tmp_path / "home",
        project_id="p1",
        project_dir=project_dir,
        publish=lambda pid, kind, run_id, payload: published.append((kind, payload)),
    )


def _submitted_task(
    tmp_path: Path, *, reviewer: str | None = "commander", artifacts: list[str] | None = None
) -> t.Task:
    store = TaskStore(tmp_path / "state.db")
    task = store.create(
        project_id="p1",
        title="写文档",
        acceptance_criteria="有 README",
        assignee_role_id="writer",
        reviewer_role_id=reviewer,
    )
    for target in (t.ASSIGNED, t.RUNNING, t.SUBMITTED):
        task = store.transition(
            project_id="p1", task_id=task.id, target=target, actor_type="system",
            artifact_paths=artifacts if target == t.SUBMITTED else None,
        )
    return task


@dataclass
class _ReviewRun:
    result: ReviewResult | None


def _patch_review(monkeypatch: pytest.MonkeyPatch, result: ReviewResult) -> None:
    import app.models.config as model_config

    # run_review 打桩后仍需绕过模型解析（测试环境没有 settings.yaml）
    monkeypatch.setattr(model_config, "resolve", lambda *a, **k: object())
    monkeypatch.setattr(
        review_runtime, "run_review", lambda *a, **k: _ReviewRun(result=result)
    )


def test_review_pass_then_accept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """检查通过 → awaiting_human → 人确认 → accepted，全套状态与事件落库。"""
    project_dir = _project(tmp_path)
    published: list = []
    service = _service(tmp_path, project_dir, published)
    task = _submitted_task(tmp_path)
    _patch_review(
        monkeypatch, ReviewResult(passed=True, summary="达标", issues=[])
    )

    outcome = service.run_review(task)
    assert outcome["passed"] is True
    assert outcome["state"] == t.AWAITING_HUMAN

    detail = service.review_detail(task)
    assert detail["review"]["summary"] == "达标"

    final = service.accept(TaskStore(tmp_path / "state.db").get("p1", task.id))  # type: ignore[arg-type]
    assert final.state == t.ACCEPTED
    kinds = [kind for kind, _ in published]
    assert "review.requested" in kinds
    assert "task.awaiting_human" in kinds
    assert "task.accepted" in kinds


def test_review_fail_goes_supervising(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """检查不通过 → supervising，不直接到 awaiting_human。"""
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir, [])
    task = _submitted_task(tmp_path)
    _patch_review(
        monkeypatch, ReviewResult(passed=False, summary="不达标", issues=["缺 README"])
    )

    outcome = service.run_review(task)
    assert outcome["passed"] is False
    assert outcome["state"] == t.SUPERVISING


def test_missing_reviewer_is_rejected(tmp_path: Path) -> None:
    """没指定检查角色就跑检查要报错，不能默认用一个角色顶替。"""
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir, [])
    task = _submitted_task(tmp_path, reviewer=None)
    with pytest.raises(ReviewError):
        service.run_review(task)


def test_reviewer_same_as_assignee_is_rejected(tmp_path: Path) -> None:
    """检查角色不能等于执行角色（自检无意义）。"""
    project_dir = _project(tmp_path)
    # 造一个 assignee=commander、reviewer=commander 的任务（绕过 TaskPort，直接测编排红线）
    store = TaskStore(tmp_path / "state.db")
    created = store.create(
        project_id="p1", title="自检", acceptance_criteria="x",
        assignee_role_id="commander", reviewer_role_id="commander",
    )
    for target in (t.ASSIGNED, t.RUNNING, t.SUBMITTED):
        created = store.transition(
            project_id="p1", task_id=created.id, target=target, actor_type="system"
        )
    service = _service(tmp_path, project_dir, [])
    with pytest.raises(ReviewError):
        service.run_review(created)


def test_accept_requires_awaiting_human(tmp_path: Path) -> None:
    """submitted 状态直接确认要报错，不能跳过检查。"""
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir, [])
    task = _submitted_task(tmp_path)
    with pytest.raises(ReviewError):
        service.accept(task)


def test_reject_goes_supervising(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """人驳回 → supervising，并记 supervision.requested 事件。"""
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir, [])
    task = _submitted_task(tmp_path)
    _patch_review(monkeypatch, ReviewResult(passed=True, summary="达标"))
    service.run_review(task)

    moved = service.reject(
        TaskStore(tmp_path / "state.db").get("p1", task.id),  # type: ignore[arg-type]
        reason="需求理解错",
    )
    assert moved.state == t.SUPERVISING
    events = EventStore(tmp_path / "state.db").after("p1", 0)
    assert any(e["type"] == "supervision.requested" and e["task_id"] == task.id for e in events)


def _submitted_task_with_artifacts(tmp_path: Path, artifacts: list[str]) -> t.Task:
    """造一个执行角色已申报产物的 submitted 任务（产物路径随提交迁移写入）。"""
    return _submitted_task(tmp_path, artifacts=artifacts)


def test_gate_rejects_empty_checked_artifacts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """执行角色报了产物，检查角色却没声明核对任何路径 → 门禁打回 supervising。"""
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir, [])
    (project_dir / "README.md").write_text("hi", encoding="utf-8")
    task = _submitted_task_with_artifacts(tmp_path, ["README.md"])
    _patch_review(monkeypatch, ReviewResult(passed=True, summary="达标", checked_artifacts=[]))

    outcome = service.run_review(task)
    assert outcome["passed"] is False
    assert outcome["state"] == t.SUPERVISING
    detail = service.review_detail(task)
    assert any("未声明核对" in issue for issue in detail["review"]["issues"])


def test_gate_rejects_uncovered_artifact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """检查角色只核对了部分产物，漏掉的执行产物 → 门禁打回。"""
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir, [])
    (project_dir / "README.md").write_text("hi", encoding="utf-8")
    (project_dir / "notes.txt").write_text("hi", encoding="utf-8")
    task = _submitted_task_with_artifacts(tmp_path, ["README.md", "notes.txt"])
    _patch_review(
        monkeypatch,
        ReviewResult(passed=True, summary="达标", checked_artifacts=["README.md"]),
    )

    outcome = service.run_review(task)
    assert outcome["passed"] is False
    assert outcome["state"] == t.SUPERVISING
    detail = service.review_detail(task)
    assert any("未核对执行产物" in issue and "notes.txt" in issue for issue in detail["review"]["issues"])


def test_gate_rejects_nonexistent_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """检查角色声称核对的产物路径实际不存在 → 门禁打回（防对着空气说通过）。"""
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir, [])
    task = _submitted_task_with_artifacts(tmp_path, ["README.md"])
    # 不创建 README.md，检查角色却声称核对了它
    _patch_review(
        monkeypatch,
        ReviewResult(passed=True, summary="达标", checked_artifacts=["README.md"]),
    )

    outcome = service.run_review(task)
    assert outcome["passed"] is False
    assert outcome["state"] == t.SUPERVISING
    detail = service.review_detail(task)
    assert any("路径不存在" in issue and "README.md" in issue for issue in detail["review"]["issues"])


def test_gate_accepts_real_checked_artifact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """检查角色实际核对了存在的产物 → 门禁放行，正常进 awaiting_human。"""
    project_dir = _project(tmp_path)
    service = _service(tmp_path, project_dir, [])
    (project_dir / "README.md").write_text("hi", encoding="utf-8")
    (project_dir / "notes.txt").write_text("hi", encoding="utf-8")
    task = _submitted_task_with_artifacts(tmp_path, ["README.md", "notes.txt"])
    _patch_review(
        monkeypatch,
        ReviewResult(passed=True, summary="达标", checked_artifacts=["README.md", "notes.txt"]),
    )

    outcome = service.run_review(task)
    assert outcome["passed"] is True
    assert outcome["state"] == t.AWAITING_HUMAN
