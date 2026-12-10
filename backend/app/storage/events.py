"""事件流仓储：追加式写入与按游标读取。

事件是运行态的审计底账，也是 SSE 的数据源；只追加，不修改。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from app.core.clock import now_iso
from app.core.db import init_db

# 单次订阅最多回放多少条，防止长会话一次吐出全部历史
REPLAY_LIMIT = 500


class EventStore:
    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path

    def append(
        self,
        *,
        project_id: str,
        type: str,
        actor_type: str = "commander",
        actor_id: str | None = None,
        run_id: str | None = None,
        session_id: str | None = None,
        task_id: str | None = None,
        payload: dict[str, Any] | None = None,
        reason: str | None = None,
        trace_id: str | None = None,
        span_id: str | None = None,
        parent_span_id: str | None = None,
        role_id: str | None = None,
        tokens_in: int = 0,
        tokens_out: int = 0,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
    ) -> dict[str, Any]:
        """写一条事件并返回它（含自增 id，前端拿它当游标）。

        session_id 标记归属会话；前端 SSE 据此过滤，不再靠 run_id 反推。
        trace/span/role/tokens 是可观测字段，可选参数，旧调用不传也能写。
        """
        stamp = now_iso()
        conn = init_db(self._db_path)
        try:
            cursor = conn.execute(
                """INSERT INTO events
                   (project_id, session_id, task_id, run_id, type, actor_type, actor_id, reason,
                    payload, created_at, trace_id, span_id, parent_span_id, role_id,
                    tokens_in, tokens_out, cache_read_tokens, cache_write_tokens)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    project_id,
                    session_id,
                    task_id,
                    run_id,
                    type,
                    actor_type,
                    actor_id,
                    reason,
                    json.dumps(payload or {}, ensure_ascii=False),
                    stamp,
                    trace_id,
                    span_id,
                    parent_span_id,
                    role_id,
                    tokens_in,
                    tokens_out,
                    cache_read_tokens,
                    cache_write_tokens,
                ),
            )
            conn.commit()
            event_id = int(cursor.lastrowid)
        finally:
            conn.close()
        return {
            "id": event_id,
            "type": type,
            "project_id": project_id,
            "session_id": session_id,
            "task_id": task_id,
            "run_id": run_id,
            "payload": payload or {},
            "created_at": stamp,
            "trace_id": trace_id,
            "span_id": span_id,
            "parent_span_id": parent_span_id,
            "role_id": role_id,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cache_read_tokens": cache_read_tokens,
            "cache_write_tokens": cache_write_tokens,
        }

    def after(self, project_id: str, last_id: int, limit: int = REPLAY_LIMIT) -> list[dict[str, Any]]:
        """取游标之后的事件，按 id 正序；断线重连就靠它补齐。"""
        conn = init_db(self._db_path)
        try:
            rows = conn.execute(
                """SELECT * FROM events WHERE project_id = ? AND id > ?
                   ORDER BY id ASC LIMIT ?""",
                (project_id, last_id, limit),
            ).fetchall()
        finally:
            conn.close()
        return [_row_to_event(row) for row in rows]

    def for_task(
        self, project_id: str, task_id: str, *, type: str | None = None
    ) -> list[dict[str, Any]]:
        """按任务查全部事件，不受回放 limit 影响；复盘详情要查全不能靠 after(0)。"""
        conn = init_db(self._db_path)
        try:
            if type:
                rows = conn.execute(
                    "SELECT * FROM events WHERE project_id = ? AND task_id = ? AND type = ? "
                    "ORDER BY id ASC",
                    (project_id, task_id, type),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM events WHERE project_id = ? AND task_id = ? ORDER BY id ASC",
                    (project_id, task_id),
                ).fetchall()
        finally:
            conn.close()
        return [_row_to_event(row) for row in rows]

    def for_type(
        self,
        type: str,
        *,
        project_id: str | None = None,
        role_id: str | None = None,
        task_id: str | None = None,
        session_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """按事件类型查全部事件，四维标签按需筛选，不受回放 limit 影响。

        不传 project_id 即跨项目查询（用量聚合要按角色/任务/会话切分）。
        """
        clauses = ["type = ?"]
        params: list[Any] = [type]
        for column, value in (
            ("project_id", project_id),
            ("role_id", role_id),
            ("task_id", task_id),
            ("session_id", session_id),
        ):
            if value is not None:
                clauses.append(f"{column} = ?")
                params.append(value)
        conn = init_db(self._db_path)
        try:
            rows = conn.execute(
                f"SELECT * FROM events WHERE {' AND '.join(clauses)} ORDER BY id ASC",
                params,
            ).fetchall()
        finally:
            conn.close()
        return [_row_to_event(row) for row in rows]

    def latest_activity(self, project_id: str) -> str | None:
        """项目最近活动时间；项目卡片据此排序与显示相对时间。"""
        conn = init_db(self._db_path)
        try:
            row = conn.execute(
                "SELECT MAX(created_at) AS latest FROM events WHERE project_id = ?",
                (project_id,),
            ).fetchone()
        finally:
            conn.close()
        return str(row["latest"]) if row and row["latest"] else None

    def latest_id(self, project_id: str) -> int:
        conn = init_db(self._db_path)
        try:
            row = conn.execute(
                "SELECT MAX(id) AS last FROM events WHERE project_id = ?", (project_id,)
            ).fetchone()
        finally:
            conn.close()
        return int(row["last"] or 0) if row else 0


def _row_to_event(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "type": row["type"],
        "project_id": row["project_id"],
        "session_id": row["session_id"],
        "task_id": row["task_id"],
        "run_id": row["run_id"],
        "payload": _load(row["payload"]),
        "created_at": row["created_at"],
        "trace_id": row["trace_id"],
        "span_id": row["span_id"],
        "parent_span_id": row["parent_span_id"],
        "role_id": row["role_id"],
        "tokens_in": row["tokens_in"],
        "tokens_out": row["tokens_out"],
        "cache_read_tokens": row["cache_read_tokens"],
        "cache_write_tokens": row["cache_write_tokens"],
    }


def _load(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


__all__ = ["EventStore", "REPLAY_LIMIT"]
