"""编排层：提案的生成、编辑、审批与应用。

只有这里能把提案变成磁盘上的框架文件；LLM 与 API 都只能提交提案。
"""

from __future__ import annotations

from pathlib import Path

from app.bootstrap.apply import FileChange, apply_changes, validate_proposal
from app.bootstrap.diff import render_diff
from app.domain.proposal import (
    PROPOSAL_TYPES,
    STATUS_APPLIED,
    STATUS_APPROVED,
    STATUS_FAILED,
    STATUS_REJECTED,
    TYPE_LESSON_DISPOSAL,
    Proposal,
    ProposalError,
)
from app.domain.project import ProjectError
from app.orchestrator.lesson_disposal import apply_lesson_disposal
from app.storage.proposals import ProposalStore


class ProposalService:
    """提案生命周期。构造时注入项目目录解析函数，避免直接依赖项目服务。"""

    def __init__(self, store: ProposalStore, project_dir: str | Path) -> None:
        self._store = store
        self._project_dir = Path(project_dir)

    @property
    def project_dir(self) -> Path:
        return self._project_dir

    def create(
        self,
        *,
        project_id: str,
        type: str,
        files: list[dict],
        reason: str,
        created_by: str = "commander",
    ) -> Proposal:
        """生成提案：先算 diff 再入库，diff 是审批页的主要依据。"""
        if type not in PROPOSAL_TYPES:
            raise ProposalError(f"未知提案类型：{type}")
        # shortcut: 多提案可共存，仅框架提案要求 files 非空，lesson_disposal 走专用入口
        if type != TYPE_LESSON_DISPOSAL and not files:
            raise ProposalError("提案必须包含至少一个文件变更")

        changes = _to_changes(files)
        # 入库前校验：坏提案当场挡住，别等用户点确认才失败（Issue #7）
        validate_proposal(self._project_dir, changes)
        diff = render_diff(self._project_dir, changes)
        return self._store.create(
            project_id=project_id,
            type=type,
            files_raw=files,
            reason=reason,
            diff=diff,
            created_by=created_by,
        )

    def edit(self, proposal_id: str, files: list[dict]) -> Proposal:
        """人编辑提案内容后重算 diff；写入前不碰磁盘。"""
        changes = _to_changes(files)
        # 编辑同样不能把提案改成坏框架（Issue #7）
        validate_proposal(self._project_dir, changes)
        diff = render_diff(self._project_dir, changes)
        return self._store.replace_files(proposal_id, files, diff)

    def create_lesson_disposal(
        self,
        project_id: str,
        entries: list[dict],
        reason: str,
        created_by: str = "role",
    ) -> Proposal:
        """经验处置提案：files 为空，diff 只作占位，真正内容在 entries。"""
        if not entries:
            raise ProposalError("经验处置提案必须包含至少一条条目")
        return self._store.create(
            project_id=project_id,
            type=TYPE_LESSON_DISPOSAL,
            files_raw=[],
            reason=reason,
            diff="",
            created_by=created_by,
            entries=entries,
        )

    def edit_entries(self, proposal_id: str, entries: list[dict]) -> Proposal:
        """人逐条改文字/去向；编辑后原样落盘，不重算 diff。"""
        return self._store.replace_entries(proposal_id, entries)

    def reject(self, proposal_id: str, *, decided_by: str, reason: str | None = None) -> Proposal:
        return self._store.set_status(
            proposal_id, STATUS_REJECTED, decided_by=decided_by, error=reason
        )

    def approve(self, proposal_id: str, *, decided_by: str) -> Proposal:
        """人确认后立刻应用。应用失败保留原文件，提案标记 failed 并带原因。"""
        proposal = self._store.get(proposal_id)
        self._store.set_status(proposal_id, STATUS_APPROVED, decided_by=decided_by)

        try:
            if proposal.type == TYPE_LESSON_DISPOSAL:
                apply_lesson_disposal(self._project_dir, proposal.entries)
            else:
                apply_changes(self._project_dir, proposal.to_changes())
        except (ProjectError, ValueError, OSError) as exc:
            # 已批准但落盘失败：记下原因，人可重新发起修复提案
            return self._store.set_status(proposal_id, STATUS_FAILED, error=str(exc))

        return self._store.set_status(proposal_id, STATUS_APPLIED)


def _to_changes(files: list[dict]) -> list[FileChange]:
    """把 API/LLM 传来的文件列表转成 FileChange，路径规则由 apply 层再校验。"""
    if not files:
        raise ProposalError("提案必须包含至少一个文件变更")
    changes: list[FileChange] = []
    for item in files:
        path = str(item.get("path") or "").strip().replace("\\", "/")
        content = item.get("content")
        if not path or not isinstance(content, str):
            raise ProposalError("每个文件变更都需要 path 与 content")
        changes.append(FileChange(path=path, content=content))
    return changes
