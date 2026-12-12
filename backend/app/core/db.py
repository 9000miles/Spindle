"""SQLite 运行态存储：建表与连接。

运行态统一放工作区级 state.db，所有表带 project_id。
bootstrap 阶段 .spindle/ 尚未创建，项目级库无从谈起；拆库留到多项目并发
真的成为瓶颈时再做（见 Docs/设计/数据模型与状态机.md 的待确认决策）。
"""

from __future__ import annotations

import sqlite3
from collections import OrderedDict
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS change_proposals (
    id             TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL,
    type           TEXT NOT NULL,
    payload        TEXT NOT NULL,
    edited_payload TEXT,
    diff           TEXT,
    status         TEXT NOT NULL,
    created_by     TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    edited_at      TEXT,
    decided_by     TEXT,
    decided_at     TEXT,
    reason         TEXT,
    error          TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    id               TEXT PRIMARY KEY,
    project_id       TEXT NOT NULL,
    type             TEXT NOT NULL,
    thread_id        TEXT,
    status           TEXT NOT NULL DEFAULT 'idle',
    name             TEXT,
    model_provider   TEXT,
    model_name       TEXT,
    reasoning_effort TEXT,
    created_at       TEXT NOT NULL,
    last_active_at   TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_sessions_project_type
    ON sessions (project_id, type);

CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    run_id     TEXT,
    kind       TEXT NOT NULL,
    content    TEXT NOT NULL,
    payload    TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages (session_id, id);

CREATE TABLE IF NOT EXISTS runs (
    id         TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    run_type   TEXT NOT NULL,
    task_id    TEXT,
    role_id    TEXT,
    thread_id  TEXT,
    status     TEXT NOT NULL,
    attempt    INTEGER NOT NULL DEFAULT 1,
    started_at TEXT,
    ended_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_project ON runs (project_id, status);

CREATE TABLE IF NOT EXISTS events (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id        TEXT NOT NULL,
    session_id        TEXT,
    task_id           TEXT,
    run_id            TEXT,
    type              TEXT NOT NULL,
    actor_type        TEXT NOT NULL,
    actor_id          TEXT,
    reason            TEXT,
    payload           TEXT NOT NULL DEFAULT '{}',
    created_at        TEXT NOT NULL,
    trace_id          TEXT,
    span_id           TEXT,
    parent_span_id    TEXT,
    role_id           TEXT,
    tokens_in         INTEGER NOT NULL DEFAULT 0,
    tokens_out        INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    cache_write_tokens INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_events_project ON events (project_id, id);

CREATE TABLE IF NOT EXISTS tasks (
    id                  TEXT PRIMARY KEY,
    project_id          TEXT NOT NULL,
    title               TEXT NOT NULL,
    state               TEXT NOT NULL,
    assignee_role_id    TEXT,
    reviewer_role_id    TEXT,
    acceptance_criteria TEXT NOT NULL DEFAULT '',
    dispatch_text       TEXT NOT NULL DEFAULT '',
    dispatch_mode       TEXT NOT NULL DEFAULT 'now',
    kind                TEXT NOT NULL DEFAULT 'normal',
    parent_task_id      TEXT,
    artifact_paths      TEXT NOT NULL DEFAULT '[]',
    summary             TEXT NOT NULL DEFAULT '',
    attempt             INTEGER NOT NULL DEFAULT 1,
    dispatched_by       TEXT NOT NULL DEFAULT 'commander',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks (project_id, state);

CREATE TABLE IF NOT EXISTS reviews (
    project_id         TEXT NOT NULL,
    task_id            TEXT NOT NULL,
    passed             INTEGER NOT NULL,
    summary            TEXT NOT NULL DEFAULT '',
    issues             TEXT NOT NULL DEFAULT '[]',
    checked_artifacts  TEXT NOT NULL DEFAULT '[]',
    reviewer_role_id   TEXT,
    created_at         TEXT NOT NULL,
    PRIMARY KEY (project_id, task_id)
);

CREATE TABLE IF NOT EXISTS task_dependencies (
    task_id          TEXT NOT NULL,
    depends_on_task_id TEXT NOT NULL,
    PRIMARY KEY (task_id, depends_on_task_id)
);

-- 锁作用域是项目内路径：不同项目的同名文件互不干扰
CREATE TABLE IF NOT EXISTS path_locks (
    project_id  TEXT NOT NULL,
    path        TEXT NOT NULL,
    task_id     TEXT,
    run_id      TEXT,
    acquired_at TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    PRIMARY KEY (project_id, path)
);

CREATE TABLE IF NOT EXISTS lesson_candidates (
    id               TEXT PRIMARY KEY,
    project_id       TEXT NOT NULL,
    task_id          TEXT NOT NULL,
    run_id           TEXT,
    role_id          TEXT NOT NULL,
    content          TEXT NOT NULL,
    suggested_target TEXT NOT NULL DEFAULT '',
    status           TEXT NOT NULL DEFAULT 'proposed',
    created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lesson_candidates_project ON lesson_candidates (project_id, status);

CREATE TABLE IF NOT EXISTS lesson_decisions (
    id             TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL,
    candidate_id   TEXT NOT NULL UNIQUE,
    target         TEXT NOT NULL,
    reason         TEXT NOT NULL,
    decided_by     TEXT NOT NULL,
    applied_run_id TEXT,
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lesson_decisions_project ON lesson_decisions (project_id);

-- 思考档位探测结果缓存：每个 provider/model 探测一次，换模型自动重新探测。
-- efforts 是逗号分隔的档位清单，空串表示该模型不支持思考档位。
CREATE TABLE IF NOT EXISTS effort_probes (
    provider    TEXT NOT NULL,
    model       TEXT NOT NULL,
    efforts     TEXT NOT NULL,
    probed_at   TEXT NOT NULL,
    PRIMARY KEY (provider, model)
);
"""


# 每个库留一个常驻连接。SQLite 在最后一个连接关闭时会删掉 -wal 文件，下个连接
# 又要重建它；事件流逐 token 写入，这个「建了又删」的循环每次约 130ms，把推送压到
# 7 条/秒（模型输出看起来一个字一个字往外崩）。留一个不关闭的空闲连接即可消掉它，
# 实测单条写入从 135ms 降到 2ms。锚点只占位，不查数据。
_anchors: OrderedDict[Path, sqlite3.Connection] = OrderedDict()
# 只留少量锚点：测试会为每个用例建临时库，不设上限会攒下几百个连接不释放。
_ANCHOR_LIMIT = 4


def _anchor(db_path: Path) -> None:
    existing = _anchors.pop(db_path, None)
    if existing is not None:
        _anchors[db_path] = existing
        return
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("SELECT 1").fetchone()
    _anchors[db_path] = conn
    while len(_anchors) > _ANCHOR_LIMIT:
        _, evicted = _anchors.popitem(last=False)
        evicted.close()


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    _anchor(db_path)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # journal_mode=WAL 存在库文件里，锚点已设过；synchronous 是每连接设置，必须重设
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: Path) -> sqlite3.Connection:
    conn = connect(db_path)
    conn.executescript(SCHEMA)
    # 老库缺列时显式补上，避免升级后一用任务就报错
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(tasks)")}
    if "name" not in {row["name"] for row in conn.execute("PRAGMA table_info(sessions)")}:
        conn.execute("ALTER TABLE sessions ADD COLUMN name TEXT")
    if "dispatch_mode" not in columns:
        conn.execute(
            "ALTER TABLE tasks ADD COLUMN dispatch_mode TEXT NOT NULL DEFAULT 'now'"
        )
    if "dispatch_text" not in columns:
        conn.execute(
            "ALTER TABLE tasks ADD COLUMN dispatch_text TEXT NOT NULL DEFAULT ''"
        )
    # 老库的任务都是普通任务；记忆更新任务新增后按 normal 补齐，不改既有语义。
    if "kind" not in columns:
        conn.execute(
            "ALTER TABLE tasks ADD COLUMN kind TEXT NOT NULL DEFAULT 'normal'"
        )
    # 派单人：取消任务要通知到派它的人，老库统一按总指挥补，避免空值分不清谁派的。
    if "dispatched_by" not in columns:
        conn.execute(
            "ALTER TABLE tasks ADD COLUMN dispatched_by TEXT NOT NULL DEFAULT 'commander'"
        )
    # 会话级模型与思考档位：人在对话页当场选的，覆盖三级配置；空表示跟随默认。
    session_columns = {row["name"] for row in conn.execute("PRAGMA table_info(sessions)")}
    for column in ("model_provider", "model_name", "reasoning_effort"):
        if column not in session_columns:
            conn.execute(f"ALTER TABLE sessions ADD COLUMN {column} TEXT")
    # 老库的事件没有 session_id，补列后由新写入逐步填充；历史事件留空不归属任何会话。
    event_columns = {row["name"] for row in conn.execute("PRAGMA table_info(events)")}
    if "session_id" not in event_columns:
        conn.execute("ALTER TABLE events ADD COLUMN session_id TEXT")
    # 老库缺事件可观测字段时逐列补上：文本列缺省留空，token 计数按 0 补，
    # 历史事件没有观测数据，用 0 表示「未记录」而不是伪造数值。
    for column in ("trace_id", "span_id", "parent_span_id", "role_id"):
        if column not in event_columns:
            conn.execute(f"ALTER TABLE events ADD COLUMN {column} TEXT")
    for column in ("tokens_in", "tokens_out", "cache_read_tokens", "cache_write_tokens"):
        if column not in event_columns:
            conn.execute(
                f"ALTER TABLE events ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0"
            )
    # 老库的检查结论没有产物核对记录，补列后按空列表处理；历史结论不伪造核对记录
    review_columns = {row["name"] for row in conn.execute("PRAGMA table_info(reviews)")}
    if "checked_artifacts" not in review_columns:
        conn.execute("ALTER TABLE reviews ADD COLUMN checked_artifacts TEXT NOT NULL DEFAULT '[]'")
    # 老库的 path_locks 主键只有 path，跨项目同名路径会串锁。锁是运行态临时数据，
    # 进程重启本就该重新申请，重建表即可，不迁移旧锁记录。
    lock_pk = {row["name"]: row["pk"] for row in conn.execute("PRAGMA table_info(path_locks)")}
    if lock_pk and lock_pk.get("path") == 1 and not lock_pk.get("project_id"):
        conn.execute("DROP TABLE path_locks")
        conn.execute(
            """CREATE TABLE path_locks (
                   project_id TEXT NOT NULL,
                   path TEXT NOT NULL,
                   task_id TEXT,
                   run_id TEXT,
                   acquired_at TEXT NOT NULL,
                   expires_at TEXT NOT NULL,
                   PRIMARY KEY (project_id, path)
               )"""
        )
    conn.commit()
    return conn
