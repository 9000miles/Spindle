"""会话与消息仓储：读写工作区级 state.db。

会话在首次发消息时惰性创建，避免"打开项目就建会话"留下一堆空壳。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from app.core.clock import now_iso
from app.core.db import init_db
from app.domain.chat import (
    KIND_ASSISTANT,
    KIND_SYSTEM,
    KIND_USER,
    MESSAGE_KINDS,
    SESSION_COMMANDER,
    ChatError,
    Message,
    Session,
    new_session_id,
    parse_payload,
)

# 一次拉多少条历史；再多前端也读不完，翻页留到确实需要时
HISTORY_LIMIT = 500


class ChatStore:
    """对话唯一写入口；消息只追加，不更新不删除。"""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        return init_db(self._db_path)

    def ensure_session(self, project_id: str, session_type: str = SESSION_COMMANDER) -> Session:
        """取或建会话；(project_id, type) 唯一，所以并发创建由索引兜底。"""
        existing = self.get_session(project_id, session_type)
        if existing is not None:
            return existing

        session_id = new_session_id()
        stamp = now_iso()
        conn = self._connect()
        try:
            conn.execute(
                """INSERT OR IGNORE INTO sessions
                   (id, project_id, type, status, created_at, last_active_at)
                   VALUES (?, ?, ?, 'idle', ?, ?)""",
                (session_id, project_id, session_type, stamp, stamp),
            )
            conn.commit()
        finally:
            conn.close()

        session = self.get_session(project_id, session_type)
        if session is None:  # pragma: no cover - 只有库被删才会走到
            raise ChatError("会话创建失败")
        return session

    def get_session(self, project_id: str, session_type: str = SESSION_COMMANDER) -> Session | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM sessions WHERE project_id = ? AND type = ?",
                (project_id, session_type),
            ).fetchone()
        finally:
            conn.close()
        return _row_to_session(row) if row else None

    def add_message(
        self,
        *,
        session_id: str,
        kind: str,
        content: str,
        run_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Message:
        """追加一条消息并刷新会话活跃时间；消息是追加式，不提供修改接口。"""
        if kind not in MESSAGE_KINDS:
            raise ChatError(f"未知的消息类型：{kind}")
        stamp = now_iso()
        conn = self._connect()
        try:
            cursor = conn.execute(
                """INSERT INTO messages (session_id, run_id, kind, content, payload, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    session_id,
                    run_id,
                    kind,
                    content,
                    json.dumps(payload, ensure_ascii=False) if payload else None,
                    stamp,
                ),
            )
            conn.execute(
                "UPDATE sessions SET last_active_at = ? WHERE id = ?", (stamp, session_id)
            )
            conn.commit()
            message_id = int(cursor.lastrowid)
        finally:
            conn.close()
        return Message(
            id=message_id,
            session_id=session_id,
            kind=kind,
            content=content,
            run_id=run_id,
            payload=payload or {},
            created_at=stamp,
        )

    def messages(self, session_id: str, limit: int = HISTORY_LIMIT) -> list[Message]:
        """按时间正序返回最近 limit 条；超长会话只取尾部，前端按需再翻。"""
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT * FROM messages WHERE session_id = ?
                   ORDER BY id DESC LIMIT ?""",
                (session_id, limit),
            ).fetchall()
        finally:
            conn.close()
        return [_row_to_message(row) for row in reversed(rows)]

    def get_message(self, message_id: int) -> Message | None:
        """按 id 取一条；运行结束时用它回读，保证 id 类型与历史接口一致。"""
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
        finally:
            conn.close()
        return _row_to_message(row) if row else None

    def history_for_llm(self, session_id: str, limit: int = HISTORY_LIMIT) -> list[dict[str, str]]:
        """转成模型消息；系统消息只是给人看的分隔，不进上下文。"""
        return [
            message.to_llm()
            for message in self.messages(session_id, limit)
            if message.kind in (KIND_USER, KIND_ASSISTANT)
        ]

    def group_members(self, session_id: str) -> list[str]:
        """群成员存在首条用户消息的 payload 里；不为每次 @ 单建一张表。"""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT payload FROM messages WHERE session_id = ? AND kind = ? ORDER BY id LIMIT 1",
                (session_id, KIND_USER),
            ).fetchone()
        finally:
            conn.close()
        if not row:
            return []
        payload = parse_payload(row["payload"])
        members = payload.get("members")
        return [item for item in members if isinstance(item, str)] if isinstance(members, list) else []

    def summaries(self, project_id: str) -> list[dict[str, Any]]:
        """每个会话取最近一条往来，供总指挥页对话块总览；空会话不占位置。"""
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT s.type AS session_type, m.kind AS last_kind,
                          m.content AS last_content, m.created_at AS last_at,
                          s.last_active_at
                   FROM sessions s
                   JOIN messages m ON m.id = (
                       SELECT id FROM messages WHERE session_id = s.id
                       ORDER BY id DESC LIMIT 1
                   )
                   WHERE s.project_id = ?
                   ORDER BY s.last_active_at DESC""",
                (project_id,),
            ).fetchall()
        finally:
            conn.close()
        return [dict(row) for row in rows]


def _row_to_session(row: sqlite3.Row) -> Session:
    return Session(
        id=row["id"],
        project_id=row["project_id"],
        type=row["type"],
        status=row["status"],
        created_at=row["created_at"],
        last_active_at=row["last_active_at"],
    )


def _row_to_message(row: sqlite3.Row) -> Message:
    return Message(
        id=int(row["id"]),
        session_id=row["session_id"],
        kind=row["kind"],
        content=row["content"],
        run_id=row["run_id"],
        payload=parse_payload(row["payload"]),
        created_at=row["created_at"],
    )


__all__ = ["HISTORY_LIMIT", "ChatStore", "KIND_SYSTEM"]
