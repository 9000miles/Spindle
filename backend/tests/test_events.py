"""事件流仓储测试：可观测字段写入/读取、老库补列、缺省值与向后兼容。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.core.db import init_db
from app.storage.events import EventStore


def _store(tmp_path: Path) -> EventStore:
    return EventStore(tmp_path / "state.db")


def test_append_with_observability_fields_round_trips(tmp_path: Path) -> None:
    """新字段能原样写入并读回，after 走 _row_to_event 不能丢列。"""
    store = _store(tmp_path)
    event = store.append(
        project_id="p1",
        type="model.usage",
        role_id="writer",
        task_id="task_1",
        session_id="s1",
        trace_id="trace_1",
        span_id="span_1",
        parent_span_id="root_1",
        tokens_in=120,
        tokens_out=30,
        cache_read_tokens=80,
        cache_write_tokens=10,
        payload={"model": "test"},
    )
    assert event["role_id"] == "writer"
    assert event["trace_id"] == "trace_1"
    assert event["tokens_in"] == 120

    events = store.after("p1", 0)
    assert len(events) == 1
    row = events[0]
    assert row["trace_id"] == "trace_1"
    assert row["span_id"] == "span_1"
    assert row["parent_span_id"] == "root_1"
    assert row["role_id"] == "writer"
    assert row["tokens_in"] == 120
    assert row["tokens_out"] == 30
    assert row["cache_read_tokens"] == 80
    assert row["cache_write_tokens"] == 10


def test_append_without_new_fields_uses_defaults(tmp_path: Path) -> None:
    """旧调用不传新字段：文本为 None、token 计数为 0，不能报错。"""
    store = _store(tmp_path)
    event = store.append(project_id="p1", type="task.created")
    assert event["trace_id"] is None
    assert event["tokens_in"] == 0
    assert event["cache_read_tokens"] == 0

    row = store.after("p1", 0)[0]
    assert row["trace_id"] is None
    assert row["role_id"] is None
    assert row["tokens_in"] == 0
    assert row["tokens_out"] == 0
    assert row["cache_read_tokens"] == 0
    assert row["cache_write_tokens"] == 0


def test_old_db_gets_observability_columns(tmp_path: Path) -> None:
    """老库只有旧列时，init_db 逐列补上，历史事件读取不炸。"""
    db = tmp_path / "state.db"
    conn = sqlite3.connect(db)
    conn.execute(
        """CREATE TABLE events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id TEXT NOT NULL,
            session_id TEXT,
            task_id TEXT,
            run_id TEXT,
            type TEXT NOT NULL,
            actor_type TEXT NOT NULL,
            actor_id TEXT,
            reason TEXT,
            payload TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        )"""
    )
    conn.execute(
        """INSERT INTO events
           (project_id, session_id, task_id, run_id, type, actor_type, actor_id, reason, payload, created_at)
           VALUES ('p1', 's1', 'task_1', 'run_1', 'old.event', 'commander', 'c1', '', '{}', '2026-01-01T00:00:00')"""
    )
    conn.commit()
    conn.close()

    # 触发补列：老库缺列时 event_columns 里没有新字段，ALTER 逐列补齐。
    init_db(db)

    events = EventStore(db).after("p1", 0)
    assert len(events) == 1
    row = events[0]
    assert row["type"] == "old.event"
    assert row["trace_id"] is None
    assert row["tokens_in"] == 0
    assert row["cache_write_tokens"] == 0

    # 补列后继续写新事件也正常。
    EventStore(db).append(
        project_id="p1",
        type="model.usage",
        role_id="writer",
        trace_id="t2",
        tokens_in=50,
    )
    rows = EventStore(db).after("p1", 0)
    assert rows[1]["trace_id"] == "t2"
    assert rows[1]["tokens_in"] == 50
