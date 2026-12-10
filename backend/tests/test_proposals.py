"""提案仓储与审批流程测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.bootstrap.apply import FileChange
from app.bootstrap.schema import FRAMEWORK_VALID, check_framework
from app.domain.proposal import ProposalError
from app.orchestrator.proposals import ProposalService
from app.storage.proposals import ProposalStore

PROJECT_YAML = """spindle_version: 1
id: demo
name: 产品说明
model: inherit
"""

ORGANIZATION_YAML = """version: 1
root: commander
roles:
  - id: commander
    reports_to: null
    title: 总指挥
"""

COMMANDER_ROLE = """id: commander
name: 总指挥
type: commander
boundaries:
  read: ["**"]
  write: [".spindle/roles/commander/MEMORY.md"]
"""

FILES = [
    {"path": ".spindle/project.yaml", "content": PROJECT_YAML},
    {"path": ".spindle/organization.yaml", "content": ORGANIZATION_YAML},
    {"path": ".spindle/roles/commander/role.yaml", "content": COMMANDER_ROLE},
]


@pytest.fixture()
def service(tmp_path: Path) -> ProposalService:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    store = ProposalStore(tmp_path / "state.db")
    return ProposalService(store, project_dir)


def test_create_proposal_has_diff_and_pending(service: ProposalService) -> None:
    proposal = service.create(
        project_id="demo", type="framework_create", files=FILES, reason="项目需要组织"
    )
    assert proposal.status == "pending"
    assert "+id: demo" in proposal.diff
    assert proposal.reason == "项目需要组织"
    assert len(proposal.files) == 3


def test_multiple_pending_proposals_coexist(service: ProposalService) -> None:
    """同项目多份提案共存：审批页各自独立，不再互相阻塞。"""
    first = service.create(project_id="demo", type="framework_create", files=FILES, reason="首次")
    second = service.create(project_id="demo", type="framework_create", files=FILES, reason="再次")
    assert first.id != second.id
    # 同一秒创建的两条 created_at 相同，排序不保证先后，只断言集合与数量
    pending = service._store.list_for_project("demo", "pending")
    assert len(pending) == 2
    assert {p.id for p in pending} == {first.id, second.id}


def test_unknown_type_rejected(service: ProposalService) -> None:
    with pytest.raises(ProposalError, match="未知提案类型"):
        service.create(project_id="demo", type="whatever", files=FILES, reason="x")


def test_reason_required(service: ProposalService) -> None:
    with pytest.raises(ProposalError, match="理由"):
        service.create(project_id="demo", type="framework_create", files=FILES, reason="  ")


def test_edit_recomputes_diff(service: ProposalService) -> None:
    proposal = service.create(
        project_id="demo", type="framework_create", files=FILES, reason="首次"
    )
    edited = service.edit(
        proposal.id,
        [{"path": ".spindle/project.yaml", "content": PROJECT_YAML.replace("demo", "demo2")}],
    )
    assert edited.edited_at is not None
    assert "demo2" in edited.diff
    assert len(edited.files) == 1


def test_approve_applies_framework(service: ProposalService) -> None:
    proposal = service.create(
        project_id="demo", type="framework_create", files=FILES, reason="首次"
    )
    applied = service.approve(proposal.id, decided_by="human")
    assert applied.status == "applied"
    assert applied.decided_by == "human"
    assert check_framework(service.project_dir)[0] == FRAMEWORK_VALID


def test_approve_invalid_framework_marks_failed(service: ProposalService) -> None:
    """缺 organization.yaml 的提案能入库，但落盘校验失败必须标记 failed。"""
    proposal = service.create(
        project_id="demo",
        type="framework_create",
        files=[{"path": ".spindle/project.yaml", "content": PROJECT_YAML}],
        reason="不完整",
    )
    failed = service.approve(proposal.id, decided_by="human")
    assert failed.status == "failed"
    assert failed.error
    assert check_framework(service.project_dir)[0] != FRAMEWORK_VALID


def test_reject_leaves_disk_untouched(service: ProposalService) -> None:
    proposal = service.create(
        project_id="demo", type="framework_create", files=FILES, reason="首次"
    )
    rejected = service.reject(proposal.id, decided_by="human", reason="方案不对")
    assert rejected.status == "rejected"
    assert not (service.project_dir / ".spindle").exists()


def test_cannot_approve_twice(service: ProposalService) -> None:
    proposal = service.create(
        project_id="demo", type="framework_create", files=FILES, reason="首次"
    )
    service.approve(proposal.id, decided_by="human")
    with pytest.raises(ProposalError, match="不能从"):
        service.approve(proposal.id, decided_by="human")


def test_cannot_edit_after_decision(service: ProposalService) -> None:
    proposal = service.create(
        project_id="demo", type="framework_create", files=FILES, reason="首次"
    )
    service.reject(proposal.id, decided_by="human")
    with pytest.raises(ProposalError, match="不能编辑"):
        service.edit(proposal.id, FILES)


def test_files_survive_store_roundtrip(service: ProposalService, tmp_path: Path) -> None:
    proposal = service.create(
        project_id="demo", type="framework_create", files=FILES, reason="首次"
    )
    reloaded = ProposalStore(tmp_path / "state.db").get(proposal.id)
    assert [f.path for f in reloaded.files] == [f["path"] for f in FILES]
    assert reloaded.files[0].content == PROJECT_YAML


def test_missing_proposal_raises(service: ProposalService) -> None:
    with pytest.raises(ProposalError, match="不存在"):
        service.approve("prop_nope", decided_by="human")


def test_apply_after_edit_uses_edited_content(service: ProposalService) -> None:
    """应用以 edited_payload 为准，原 payload 只留档。"""
    proposal = service.create(
        project_id="demo", type="framework_create", files=FILES, reason="首次"
    )
    service.edit(
        proposal.id,
        [
            {"path": ".spindle/project.yaml", "content": PROJECT_YAML.replace("产品说明", "改过的名字")},
            {"path": ".spindle/organization.yaml", "content": ORGANIZATION_YAML},
            {"path": ".spindle/roles/commander/role.yaml", "content": COMMANDER_ROLE},
        ],
    )
    service.approve(proposal.id, decided_by="human")
    saved = (service.project_dir / ".spindle" / "project.yaml").read_text(encoding="utf-8")
    assert "改过的名字" in saved


def test_file_change_rejects_empty_content() -> None:
    from app.orchestrator.proposals import _to_changes

    with pytest.raises(ProposalError):
        _to_changes([{"path": ".spindle/x.yaml"}])
    with pytest.raises(ProposalError):
        _to_changes([{"path": "", "content": "x"}])
    assert _to_changes([{"path": "a\\b", "content": "x"}]) == [FileChange(path="a/b", content="x")]
