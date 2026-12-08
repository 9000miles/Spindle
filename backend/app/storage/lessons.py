"""经验候选与审核决策仓储：工作区级 state.db 的两张表。

候选是运行产物、只追加；决策一条候选只有一次。审核决定书-Arbitrary 内容不落应用细节，
应用结果（记忆 run id / 教训文件写入）由编排层回写状态与 applied_run_id。
"""

from __future__ import annotations

import secrets
import sqlite3
from pathlib import Path
from typing import Any

from app.core.clock import now_iso
from app.core.db import init_db
from app.domain.lesson import (
    STATUS_DECIDED,
    STATUS_DISCARDED,
    STATUS_PROPOSED,
    STATUS_RECORDED,
    LessonCandidate,
    LessonDecision,
)


def new_candidate_id() -> str:
    return f"lesson_{secrets.token_hex(6)}"


def new_decision_id() -> str:
    return f"decision_{secrets.token_hex(6)}"


class LessonStore:
    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path

    def add_candidate(
        self,
        *,
        project_id: str,
        task_id: str,
        run_id: str,
        role_id: str,
        content: str,
        suggested_target: str = "",
    ) -> LessonCandidate:
        """追加一条候选；同一 run 可提交多条，靠不同 id 区分。"""
        candidate = LessonCandidate(
            id=new_candidate_id(),
            project_id=project_id,
            task_id=task_id,
            run_id=run_id,
            role_id=role_id,
            content=content,
            suggested_target=suggested_target,
            status=STATUS_PROPOSED,
            created_at=now_iso(),
        )
        candidate.validate()
        conn = init_db(self._db_path)
        try:
            conn.execute(
                """INSERT INTO lesson_candidates
                   (id, project_id, task_id, run_id, role_id, content, suggested_target, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    candidate.id, project_id, task_id, run_id, role_id, content,
                    suggested_target, STATUS_PROPOSED, candidate.created_at,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return candidate

    def list_candidates(
        self, *, project_id: str, status: str | None = None, task_id: str | None = None
    ) -> list[dict[str, Any]]:
        """按项目列出候选，状态/任务过滤可选；带上决策结果供审核页显示。"""
        sql = """SELECT c.*, d.target, d.reason, d.decided_by, d.applied_run_id
                 FROM lesson_candidates c LEFT JOIN lesson_decisions d ON c.id = d.candidate_id
                 WHERE c.project_id = ?"""
        params: list[Any] = [project_id]
        if status:
            sql += " AND c.status = ?"
            params.append(status)
        if task_id:
            sql += " AND c.task_id = ?"
            params.append(task_id)
        sql += " ORDER BY c.created_at ASC, c.id ASC"
        conn = init_db(self._db_path)
        try:
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()
        return [
            {
                "id": row["id"],
                "project_id": row["project_id"],
                "task_id": row["task_id"],
                "run_id": row["run_id"],
                "role_id": row["role_id"],
                "content": row["content"],
                "suggested_target": row["suggested_target"],
                "status": row["status"],
                "created_at": row["created_at"],
                "decision": (
                    {
                        "target": row["target"],
                        "reason": row["reason"],
                        "decided_by": row["decided_by"],
                        "applied_run_id": row["applied_run_id"],
                    }
                    if row["target"] is not None else None
                ),
            }
            for row in rows
        ]

    def get_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        """单条候选详情；审核前要确认它属于哪个项目由调用方负责。"""
        conn = init_db(self._db_path)
        try:
            row = conn.execute(
                "SELECT * FROM lesson_candidates WHERE id = ?", (candidate_id,)
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        return dict(row)

    def save_decision(self, *, project_id: str, decision: LessonDecision) -> None:
        """落审核决策并把候选标为 decided；同一候选重复审会报唯一约束错。"""
        decision.validate()
        conn = init_db(self._db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """INSERT INTO lesson_decisions
                   (id, project_id, candidate_id, target, reason, decided_by, applied_run_id, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    new_decision_id(), project_id, decision.candidate_id, decision.target,
                    decision.reason, decision.decided_by, decision.applied_run_id or None,
                    decision.created_at or now_iso(),
                ),
            )
            conn.execute(
                "UPDATE lesson_candidates SET status = ? WHERE id = ?",
                (STATUS_DECIDED, decision.candidate_id),
            )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            raise ValueError("这条候选已经审核过") from exc
        finally:
            conn.close()

    def mark_status(self, candidate_id: str, status: str) -> None:
        """应用结果回写：recorded（写入成功）或 discarded（丢弃）。"""
        if status not in (STATUS_RECORDED, STATUS_DISCARDED, STATUS_DECIDED):
            raise ValueError(f"未知候选状态：{status}")
        conn = init_db(self._db_path)
        try:
            conn.execute(
                "UPDATE lesson_candidates SET status = ? WHERE id = ?", (status, candidate_id)
            )
            conn.commit()
        finally:
            conn.close()

    def set_applied_run(self, candidate_id: str, run_id: str) -> None:
        """记忆更新 run 起好后回填 run_id，供审计追踪。"""
        conn = init_db(self._db_path)
        try:
            conn.execute(
                "UPDATE lesson_decisions SET applied_run_id = ? WHERE candidate_id = ?",
                (run_id, candidate_id),
            )
            conn.commit()
        finally:
            conn.close()


__all__ = ["LessonStore", "new_candidate_id", "new_decision_id"]
