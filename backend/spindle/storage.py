from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import unicodedata
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import yaml

from .config import Settings

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", ascii_only).strip("-").lower()
    return slug[:48].strip("-")


def ensure_project_id(raw: str | None, name: str) -> str:
    if raw:
        slug = raw.strip().lower()
        if not SLUG_RE.match(slug):
            raise ValueError("项目 ID 只能包含小写字母、数字、下划线和连字符，且以字母或数字开头。")
        return slug
    slug = slugify(name)
    if not slug:
        slug = f"project-{uuid.uuid4().hex[:8]}"
    return slug


def normalize_path(path: str | Path) -> str:
    return os.path.normcase(str(Path(path).expanduser().resolve()))


def is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def safe_relative_path(raw: str) -> Path:
    """Validate a project-root-relative POSIX path."""
    if not raw or raw.startswith(("/", "\\")):
        raise ValueError(f"路径必须是项目根相对路径：{raw!r}")
    normalized = raw.replace("\\", "/")
    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if not parts:
        raise ValueError(f"路径不能为空：{raw!r}")
    if any(part == ".." for part in parts):
        raise ValueError(f"路径不能逃逸项目根：{raw!r}")
    if re.match(r"^[a-zA-Z]:", normalized):
        raise ValueError(f"路径不能是盘符绝对路径：{raw!r}")
    return Path(*parts)


def write_text_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temp.write_text(content, encoding="utf-8", newline="\n")
    os.replace(temp, path)


def read_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def dump_yaml(data: Any) -> str:
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


class Workspace:
    """Workspace registry and filesystem helpers."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = threading.RLock()
        settings.ensure_dirs()
        if not settings.registry_path.exists():
            self.write_registry([])

    def read_registry(self) -> list[dict[str, Any]]:
        with self._lock:
            if not self.settings.registry_path.exists():
                return []
            raw = yaml.safe_load(self.settings.registry_path.read_text(encoding="utf-8"))
            if raw is None:
                return []
            if not isinstance(raw, dict) or not isinstance(raw.get("projects"), list):
                raise ValueError("projects.yaml 格式无效：需要 projects 列表。")
            return [item for item in raw["projects"] if isinstance(item, dict)]

    def write_registry(self, projects: list[dict[str, Any]]) -> None:
        with self._lock:
            write_text_atomic(
                self.settings.registry_path,
                dump_yaml({"projects": projects}),
            )

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        for project in self.read_registry():
            if project.get("id") == project_id:
                return project
        return None

    def find_by_path(self, path: Path) -> dict[str, Any] | None:
        target = normalize_path(path)
        for project in self.read_registry():
            raw = project.get("path")
            if not raw:
                continue
            try:
                if normalize_path(raw) == target:
                    return project
            except (OSError, ValueError):
                continue
        return None

    def add_project(self, project: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            projects = self.read_registry()
            if any(item.get("id") == project["id"] for item in projects):
                raise ValueError(f"项目 ID 已存在：{project['id']}")
            projects.append(project)
            self.write_registry(projects)
            return project

    def update_project(self, project_id: str, **changes: Any) -> dict[str, Any]:
        with self._lock:
            projects = self.read_registry()
            for project in projects:
                if project.get("id") == project_id:
                    project.update(changes)
                    self.write_registry(projects)
                    return project
            raise KeyError(project_id)

    def project_root(self, project: dict[str, Any]) -> Path:
        raw = project.get("path")
        if not raw:
            raise ValueError("项目缺少 path。")
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = self.settings.workspace / path
        return path.resolve()


class Database:
    """Workspace-level M0 store for proposals, sessions and audit events."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.path = settings.db_path
        self.init()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection
            connection.commit()
        finally:
            connection.close()

    def init(self) -> None:
        with self.connect() as connection:
            connection.executescript(
                """
                PRAGMA journal_mode = WAL;
                CREATE TABLE IF NOT EXISTS proposals (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    type TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    edited_payload TEXT,
                    diff TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    edited_at TEXT,
                    decided_at TEXT,
                    applied_at TEXT,
                    reason TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_proposals_project
                    ON proposals(project_id, status);
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    type TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    last_active_at TEXT NOT NULL,
                    UNIQUE(project_id, type)
                );
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL,
                    type TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_project
                    ON events(project_id, id);
                """
            )

    @staticmethod
    def _proposal_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        result = dict(row)
        result["payload"] = json.loads(result["payload"])
        result["edited_payload"] = (
            json.loads(result["edited_payload"]) if result["edited_payload"] else None
        )
        result["effective_payload"] = result["edited_payload"] or result["payload"]
        return result

    def create_proposal(self, proposal: dict[str, Any]) -> dict[str, Any]:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO proposals
                (id, project_id, type, payload, edited_payload, diff, status,
                 created_at, edited_at, decided_at, applied_at, reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    proposal["id"],
                    proposal["project_id"],
                    proposal["type"],
                    json.dumps(proposal["payload"], ensure_ascii=False),
                    None,
                    proposal["diff"],
                    proposal["status"],
                    proposal["created_at"],
                    None,
                    None,
                    None,
                    None,
                ),
            )
        return self.get_proposal(proposal["id"])  # type: ignore[return-value]

    def get_proposal(self, proposal_id: str) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM proposals WHERE id = ?", (proposal_id,)
            ).fetchone()
        return self._proposal_row(row)

    def list_proposals(self, project_id: str) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM proposals WHERE project_id = ? ORDER BY created_at DESC",
                (project_id,),
            ).fetchall()
        return [self._proposal_row(row) for row in rows]  # type: ignore[misc]

    def pending_proposal(self, project_id: str) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM proposals WHERE project_id = ? AND status = 'pending' "
                "ORDER BY created_at DESC LIMIT 1",
                (project_id,),
            ).fetchone()
        return self._proposal_row(row)

    def update_proposal(self, proposal_id: str, **fields: Any) -> dict[str, Any]:
        allowed = {
            "payload",
            "edited_payload",
            "diff",
            "status",
            "edited_at",
            "decided_at",
            "applied_at",
            "reason",
        }
        values = {key: value for key, value in fields.items() if key in allowed}
        if not values:
            return self.get_proposal(proposal_id)  # type: ignore[return-value]
        for key in ("payload", "edited_payload"):
            if key in values and values[key] is not None:
                values[key] = json.dumps(values[key], ensure_ascii=False)
        assignments = ", ".join(f"{key} = ?" for key in values)
        with self.connect() as connection:
            connection.execute(
                f"UPDATE proposals SET {assignments} WHERE id = ?",
                (*values.values(), proposal_id),
            )
        return self.get_proposal(proposal_id)  # type: ignore[return-value]

    def get_or_create_session(self, project_id: str) -> dict[str, Any]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM sessions WHERE project_id = ? AND type = 'commander'",
                (project_id,),
            ).fetchone()
            if row is None:
                timestamp = now_iso()
                session_id = new_id("ses")
                connection.execute(
                    "INSERT INTO sessions (id, project_id, type, created_at, last_active_at) "
                    "VALUES (?, ?, 'commander', ?, ?)",
                    (session_id, project_id, timestamp, timestamp),
                )
                row = connection.execute(
                    "SELECT * FROM sessions WHERE id = ?", (session_id,)
                ).fetchone()
            else:
                connection.execute(
                    "UPDATE sessions SET last_active_at = ? WHERE id = ?",
                    (now_iso(), row["id"]),
                )
                row = connection.execute(
                    "SELECT * FROM sessions WHERE id = ?", (row["id"],)
                ).fetchone()
        return dict(row)  # type: ignore[arg-type]

    def add_event(self, project_id: str, event_type: str, payload: dict[str, Any] | None = None) -> None:
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO events (project_id, type, payload, created_at) VALUES (?, ?, ?, ?)",
                (
                    project_id,
                    event_type,
                    json.dumps(payload or {}, ensure_ascii=False),
                    now_iso(),
                ),
            )

    def list_events(self, project_id: str, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM events WHERE project_id = ? ORDER BY id DESC LIMIT ?",
                (project_id, limit),
            ).fetchall()
        events = []
        for row in reversed(rows):
            item = dict(row)
            item["payload"] = json.loads(item["payload"])
            events.append(item)
        return events
