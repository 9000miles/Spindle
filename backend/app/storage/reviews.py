"""检查结论仓储：一个任务一条最新检查结论。

检查结论不是任务状态（状态由 TaskStore 管），也不是运行事件（事件只追加）；
它是"这次检查说了什么"的可查询快照，给人确认时读，所以单独一张表。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from app.core.clock import now_iso
from app.core.db import init_db
from app.domain.review import ReviewResult


class ReviewStore:
    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path

    def save(
        self, *, project_id: str, task_id: str, result: ReviewResult, reviewer_role_id: str
    ) -> None:
        """保存（覆盖）任务的检查结论；一个任务只保留最新一条。"""
        conn = init_db(self._db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """INSERT INTO reviews
                   (project_id, task_id, passed, summary, issues, checked_artifacts,
                    reviewer_role_id, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(project_id, task_id) DO UPDATE SET
                     passed=excluded.passed, summary=excluded.summary,
                     issues=excluded.issues, checked_artifacts=excluded.checked_artifacts,
                     reviewer_role_id=excluded.reviewer_role_id,
                     created_at=excluded.created_at""",
                (
                    project_id,
                    task_id,
                    1 if result.passed else 0,
                    result.summary,
                    json.dumps(result.issues, ensure_ascii=False),
                    json.dumps(result.checked_artifacts, ensure_ascii=False),
                    reviewer_role_id,
                    now_iso(),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def get(self, project_id: str, task_id: str) -> dict[str, Any] | None:
        conn = init_db(self._db_path)
        try:
            row = conn.execute(
                "SELECT * FROM reviews WHERE project_id = ? AND task_id = ?",
                (project_id, task_id),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        return {
            "passed": bool(row["passed"]),
            "summary": row["summary"],
            "issues": json.loads(row["issues"] or "[]"),
            "checked_artifacts": json.loads(row["checked_artifacts"] or "[]"),
            "reviewer_role_id": row["reviewer_role_id"],
            "created_at": row["created_at"],
        }


__all__ = ["ReviewStore"]
