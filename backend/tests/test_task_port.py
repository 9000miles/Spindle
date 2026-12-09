"""派活范围测试：角色只能给自己树下的人派活，跨子树必须由共同上级来派。

组织树是活的，但「谁能派给谁」的边界不能靠提示词自觉，必须在编排层拦死。
这里用三级组织（总指挥 → 组长 → 组员）验证这条线。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domain import task as t
from app.orchestrator.tasks import TaskPort, TaskPortError
from app.storage.tasks import TaskStore

THREE_LEVEL_ORGANIZATION = """version: 1
root: commander
roles:
  - id: commander
    reports_to: null
    title: 总指挥
  - id: lead
    reports_to: commander
    title: 组长
  - id: writer
    reports_to: lead
    title: 文档工程师
  - id: other
    reports_to: commander
    title: 另一个组长
"""

ROLE_TEMPLATE = """id: {role_id}
name: {title}
type: {kind}
boundaries:
  read: ["**"]
  write: ["docs/**"]
"""


class _StubDispatcher:
    """只记被调度的任务，不真起线程；派活测试关心的是范围校验。"""

    project_id = "p1"

    def __init__(self) -> None:
        self.dispatched: list[str] = []

    def dispatch(self, task: t.Task) -> bool:
        self.dispatched.append(task.id)
        return True


def _project(tmp_path: Path) -> Path:
    spindle = tmp_path / ".spindle"
    (spindle / "roles").mkdir(parents=True)
    (spindle / "project.yaml").write_text(
        "spindle_version: 1\nid: demo\nname: 产品说明\nmodel: inherit\n", encoding="utf-8"
    )
    (spindle / "organization.yaml").write_text(THREE_LEVEL_ORGANIZATION, encoding="utf-8")
    for role_id, title, kind in (
        ("commander", "总指挥", "commander"),
        ("lead", "组长", "executor"),
        ("writer", "文档工程师", "executor"),
        ("other", "另一个组长", "executor"),
    ):
        folder = spindle / "roles" / role_id
        folder.mkdir()
        (folder / "role.yaml").write_text(
            ROLE_TEMPLATE.format(role_id=role_id, title=title, kind=kind), encoding="utf-8"
        )
    return tmp_path


def _port(tmp_path: Path) -> tuple[TaskPort, _StubDispatcher]:
    dispatcher = _StubDispatcher()
    store = TaskStore(tmp_path / "state.db")
    return TaskPort(store=store, dispatcher=dispatcher, project_dir=tmp_path), dispatcher  # type: ignore[arg-type]


def test_commander_can_dispatch_anyone(tmp_path: Path) -> None:
    """总指挥是整个组织树的根，任何角色都在它的子树里。"""
    project_dir = _project(tmp_path)
    port, dispatcher = _port(project_dir)
    for assignee in ("lead", "writer", "other"):
        created = port.create(
            title=f"给 {assignee} 的活",
            acceptance_criteria="做完了",
            assignee_role_id=assignee,
            reviewer_role_id="commander",
        )
        assert created["state"] == t.ASSIGNED
        assert created["assignee_role_id"] == assignee
    assert len(dispatcher.dispatched) == 3


def test_commander_dispatch_requires_reviewer(tmp_path: Path) -> None:
    """总指挥派活必须给出检查角色：没有检查的任务提交后会永久卡死。"""
    project_dir = _project(tmp_path)
    port, _ = _port(project_dir)
    with pytest.raises(TaskPortError):
        port.create(
            title="没检查人",
            acceptance_criteria="x",
            assignee_role_id="writer",
        )


def test_lead_dispatches_downward_with_self_as_reviewer(tmp_path: Path) -> None:
    """组长给自己组员派活，默认检查角色就是它自己：结果往上提交。"""
    project_dir = _project(tmp_path)
    port, _ = _port(project_dir)
    created = port.create(
        title="写文档",
        acceptance_criteria="有 README",
        assignee_role_id="writer",
        dispatched_by="lead",
    )
    assert created["reviewer_role_id"] == "lead"
    stored = TaskStore(tmp_path / "state.db").get("p1", created["id"])
    assert stored is not None
    assert stored.dispatched_by == "lead"


def test_lead_cannot_dispatch_outside_subtree(tmp_path: Path) -> None:
    """跨团队的需求必须交给共同上级，组长不能越权给别的组派人。"""
    project_dir = _project(tmp_path)
    port, _ = _port(project_dir)
    with pytest.raises(TaskPortError):
        port.create(
            title="越权",
            acceptance_criteria="x",
            assignee_role_id="other",
            dispatched_by="lead",
        )
    with pytest.raises(TaskPortError):
        port.create(
            title="也不能给上级派",
            acceptance_criteria="x",
            assignee_role_id="commander",
            dispatched_by="lead",
        )


def test_lead_cannot_pick_reviewer_outside_subtree(tmp_path: Path) -> None:
    """检查角色也必须在自己的子树内，否则等于绕开自己这一级。"""
    project_dir = _project(tmp_path)
    port, _ = _port(project_dir)
    with pytest.raises(TaskPortError):
        port.create(
            title="换个检查人",
            acceptance_criteria="x",
            assignee_role_id="writer",
            reviewer_role_id="other",
            dispatched_by="lead",
        )


def test_reviewer_cannot_be_assignee(tmp_path: Path) -> None:
    """自己查自己等于没有验收。"""
    project_dir = _project(tmp_path)
    port, _ = _port(project_dir)
    with pytest.raises(TaskPortError):
        port.create(
            title="自检",
            acceptance_criteria="x",
            assignee_role_id="writer",
            reviewer_role_id="writer",
        )


def test_create_with_depends_on_builds_edges(tmp_path: Path) -> None:
    """建任务时声明的依赖必须真的落到仓储，否则调度守门看不到屏障。"""
    project_dir = _project(tmp_path)
    port, dispatcher = _port(project_dir)
    upstream = port.create(
        title="上游", acceptance_criteria="x", assignee_role_id="lead",
        reviewer_role_id="commander",
    )
    downstream = port.create(
        title="下游", acceptance_criteria="x", assignee_role_id="writer",
        reviewer_role_id="commander", depends_on=[upstream["id"]],
    )
    store = TaskStore(tmp_path / "state.db")
    assert store.get("p1", downstream["id"]).depends_on == (upstream["id"],)
    assert store.dependencies(downstream["id"]) == [upstream["id"]]
    assert downstream["depends_on"] == [upstream["id"]]
    assert dispatcher.dispatched[-1] == downstream["id"]


def test_create_rejects_cross_project_dependency(tmp_path: Path) -> None:
    """跨项目的任务 id 不能拿来挂依赖，仓储层拒掉、编排层原样抛错。"""
    project_dir = _project(tmp_path)
    port, _ = _port(project_dir)
    other = TaskStore(tmp_path / "state.db").create(
        project_id="p2", title="别的项目", acceptance_criteria="x"
    )
    with pytest.raises(t.TaskError):
        port.create(
            title="跨项目依赖", acceptance_criteria="x", assignee_role_id="writer",
            reviewer_role_id="commander", depends_on=[other.id],
        )
