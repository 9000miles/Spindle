"""提案仓储：读写工作区级 state.db 的 change_proposals 表。

bootstrap 阶段项目还没有 .spindle/，提案只能存工作区级库；
框架建成后提案就地留档，不迁移（见 Docs/设计/数据模型与状态机.md §1.4）。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from app.core.clock import now_iso
from app.core.db import init_db
from app.domain.proposal import (
    STATUS_APPLIED,
    STATUS_APPROVED,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_REJECTED,
    Proposal,
    ProposalError,
    entries_from_json,
    entries_to_json,
    new_proposal_id,
    parse_files,
)


class ProposalStore:
    """提案的唯一写入口；所有状态迁移都走这里，保证状态与留档一致。"""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        return init_db(self._db_path)

    def create(
        self,
        *,
        project_id: str,
        type: str,
        files_raw: list[dict],
        reason: str,
        diff: str,
        created_by: str,
        entries: list[dict] | None = None,
    ) -> Proposal:
        files = parse_files(files_raw)
        if not reason.strip():
            raise ProposalError("提案必须写明理由")
        proposal_id = new_proposal_id()
        created_at = now_iso()
        payload_data: dict[str, Any] = {
            "reason": reason.strip(),
            "files": _files_json(files),
        }
        if entries is not None:
            # 条目按人给的原样存进 payload，模型不参与改写
            payload_data["entries"] = entries_to_json(entries)
        payload = json.dumps(payload_data, ensure_ascii=False)

        conn = self._connect()
        try:
            conn.execute(
                """INSERT INTO change_proposals
                   (id, project_id, type, payload, diff, status, created_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (proposal_id, project_id, type, payload, diff, STATUS_PENDING, created_by, created_at),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get(proposal_id)

    def get(self, proposal_id: str) -> Proposal:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM change_proposals WHERE id = ?", (proposal_id,)
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            raise ProposalError(f"提案不存在：{proposal_id}")
        return _row_to_proposal(row)

    def list_for_project(self, project_id: str, status: str | None = None) -> list[Proposal]:
        conn = self._connect()
        try:
            if status:
                rows = conn.execute(
                    """SELECT * FROM change_proposals WHERE project_id = ? AND status = ?
                       ORDER BY created_at DESC""",
                    (project_id, status),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM change_proposals WHERE project_id = ? ORDER BY created_at DESC",
                    (project_id,),
                ).fetchall()
        finally:
            conn.close()
        return [_row_to_proposal(row) for row in rows]

    def pending_for_project(self, project_id: str) -> Proposal | None:
        """同一项目同时只允许一条待审批提案，避免审批页出现互相冲突的框架。"""
        rows = self.list_for_project(project_id, STATUS_PENDING)
        return rows[0] if rows else None

    def replace_files(self, proposal_id: str, files_raw: list[dict], diff: str) -> Proposal:
        """人编辑提案：只允许改待审批的提案，原 payload 保留以便追溯。"""
        proposal = self.get(proposal_id)
        if proposal.status != STATUS_PENDING:
            raise ProposalError(f"提案当前状态是 {proposal.status}，不能编辑")
        files = parse_files(files_raw)

        conn = self._connect()
        try:
            conn.execute(
                """UPDATE change_proposals
                   SET edited_payload = ?, diff = ?, edited_at = ?
                   WHERE id = ?""",
                (
                    json.dumps({"files": _files_json(files)}, ensure_ascii=False),
                    diff,
                    now_iso(),
                    proposal_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get(proposal_id)

    def replace_entries(self, proposal_id: str, entries: list[dict]) -> Proposal:
        """人逐条编辑经验处置提案；只改待审批提案，原 payload 留档追溯。"""
        proposal = self.get(proposal_id)
        if proposal.status != STATUS_PENDING:
            raise ProposalError(f"提案当前状态是 {proposal.status}，不能编辑")
        conn = self._connect()
        try:
            conn.execute(
                """UPDATE change_proposals
                   SET edited_payload = ?, edited_at = ?
                   WHERE id = ?""",
                (
                    json.dumps({"entries": entries_to_json(entries)}, ensure_ascii=False),
                    now_iso(),
                    proposal_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get(proposal_id)

    def set_status(
        self,
        proposal_id: str,
        status: str,
        *,
        decided_by: str | None = None,
        error: str | None = None,
    ) -> Proposal:
        """状态迁移集中在这里；非法迁移直接报错，不静默改库。"""
        proposal = self.get(proposal_id)
        allowed = {
            STATUS_PENDING: {STATUS_APPROVED, STATUS_REJECTED},
            STATUS_APPROVED: {STATUS_APPLIED, STATUS_FAILED},
        }
        if status not in allowed.get(proposal.status, set()):
            raise ProposalError(f"提案不能从 {proposal.status} 变成 {status}")

        conn = self._connect()
        try:
            conn.execute(
                """UPDATE change_proposals
                   SET status = ?, decided_by = COALESCE(?, decided_by),
                       decided_at = COALESCE(?, decided_at), error = ?
                   WHERE id = ?""",
                (status, decided_by, now_iso(), error, proposal_id),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get(proposal_id)


def _files_json(files: tuple) -> list[dict]:
    return [{"path": f.path, "content": f.content} for f in files]


def _row_to_proposal(row: sqlite3.Row) -> Proposal:
    """人编辑过的内容以 edited_payload 为准，原 payload 只留档。"""
    payload = _load_json(row["payload"])
    edited = _load_json(row["edited_payload"]) if row["edited_payload"] else None
    source = edited or payload
    try:
        files = parse_files(source.get("files"))
    except ProposalError as exc:
        raise ProposalError(f"提案 {row['id']} 的文件内容损坏：{exc}") from exc
    entries_raw = source.get("entries")
    entries = entries_from_json(entries_raw) if entries_raw else ()
    return Proposal(
        id=row["id"],
        project_id=row["project_id"],
        type=row["type"],
        files=files,
        reason=str(payload.get("reason") or ""),
        diff=row["diff"] or "",
        status=row["status"],
        created_by=row["created_by"],
        created_at=row["created_at"],
        edited_at=row["edited_at"],
        decided_by=row["decided_by"],
        decided_at=row["decided_at"],
        error=row["error"],
        entries=entries,
    )


def _load_json(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ProposalError(f"提案数据无法解析：{exc}") from exc
    if not isinstance(data, dict):
        raise ProposalError("提案数据必须是对象")
    return data
