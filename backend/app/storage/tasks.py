"""任务仓储：任务、依赖 DAG 与状态迁移。

状态迁移、事件写入与锁操作必须落在同一事务里，否则状态与审计会不一致。
所以这里不做"先查后改"的分离调用，而是把迁移做成一个原子操作。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from app.core.clock import now_iso
from app.core.db import init_db
from app.domain.task import (
    NEEDS_SUPERVISION,
    SUPERVISING,
    TERMINAL,
    Task,
    TaskError,
    TASK_KIND_NORMAL,
    check_transition,
    normalize_criteria,
    normalize_dispatch_mode,
    normalize_kind,
    normalize_title,
)


class TaskStore:
    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path

    def create(
        self,
        *,
        project_id: str,
        title: str,
        acceptance_criteria: str,
        assignee_role_id: str | None = None,
        reviewer_role_id: str | None = None,
        parent_task_id: str | None = None,
        task_id: str | None = None,
        dispatch_mode: str | None = None,
        dispatch_text: str = "",
        dispatched_by: str = "commander",
        kind: str = TASK_KIND_NORMAL,
    ) -> Task:
        """建任务；初始状态是 created，指派是单独的迁移。

        dispatched_by 记派单人（总指挥或某个角色 id）：取消任务时通知要送到它那里。
        """
        clean_title = normalize_title(title)
        clean_criteria = normalize_criteria(acceptance_criteria)
        mode = normalize_dispatch_mode(dispatch_mode)
        clean_kind = normalize_kind(kind)
        stamp = now_iso()
        new_id = task_id or _new_id()
        conn = init_db(self._db_path)
        try:
            conn.execute(
                """INSERT INTO tasks
                   (id, project_id, title, state, assignee_role_id, reviewer_role_id,
                    acceptance_criteria, dispatch_text, dispatch_mode, kind, parent_task_id,
                    artifact_paths, summary, attempt, dispatched_by, created_at, updated_at)
                   VALUES (?, ?, ?, 'created', ?, ?, ?, ?, ?, ?, ?, '[]', '', 1, ?, ?, ?)""",
                (
                    new_id,
                    project_id,
                    clean_title,
                    assignee_role_id,
                    reviewer_role_id,
                    clean_criteria,
                    dispatch_text,
                    mode,
                    clean_kind,
                    parent_task_id,
                    dispatched_by or "commander",
                    stamp,
                    stamp,
                ),
            )
            # 创建也进事件流：重建任务时从这里拿到初始定义与创建时间。
            conn.execute(
                """INSERT INTO events
                   (project_id, task_id, type, actor_type, actor_id, reason, payload, created_at)
                   VALUES (?, ?, 'task.created', ?, ?, ?, ?, ?)""",
                (
                    project_id,
                    new_id,
                    "system",
                    dispatched_by or "commander",
                    "任务创建",
                    json.dumps(
                        {
                            "title": clean_title,
                            "acceptance_criteria": clean_criteria,
                            "assignee_role_id": assignee_role_id,
                            "reviewer_role_id": reviewer_role_id,
                            "dispatch_mode": mode,
                            "dispatch_text": dispatch_text,
                            "kind": clean_kind,
                            "parent_task_id": parent_task_id,
                            "created_at": stamp,
                        },
                        ensure_ascii=False,
                    ),
                    stamp,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        task = self.get(project_id, new_id)
        if task is None:  # pragma: no cover - 刚插入必然存在
            raise TaskError("任务创建失败")
        return task

    def get(self, project_id: str, task_id: str) -> Task | None:
        conn = init_db(self._db_path)
        try:
            row = conn.execute(
                "SELECT * FROM tasks WHERE project_id = ? AND id = ?", (project_id, task_id)
            ).fetchone()
            # 复用连接顺带查依赖，避免每条任务开关两次库。
            return _row_to_task(row, conn) if row else None
        finally:
            conn.close()

    def count(self, project_id: str) -> int:
        """项目任务总数；项目卡片只需要数字，不读整批任务。"""
        conn = init_db(self._db_path)
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM tasks WHERE project_id = ?", (project_id,)
            ).fetchone()
        finally:
            conn.close()
        return int(row["n"])

    def list(
        self, project_id: str, *, state: str | None = None, limit: int = 200
    ) -> list[Task]:
        conn = init_db(self._db_path)
        try:
            if state:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE project_id = ? AND state = ? "
                    "ORDER BY created_at DESC LIMIT ?",
                    (project_id, state, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
                    (project_id, limit),
                ).fetchall()
            # 一次开关库、一次连接查完所有依赖：列表场景不再每行开关一次库。
            return [_row_to_task(row, conn) for row in rows]
        finally:
            conn.close()

    def revise(
        self,
        *,
        project_id: str,
        task_id: str,
        actor_type: str,
        actor_id: str | None = None,
        acceptance_criteria: str | None = None,
        dispatch_text: str | None = None,
        dispatch_mode: str | None = None,
        reason: str = "",
    ) -> Task:
        """改任务要求（验收标准 / 派活说明 / 执行时机），不改状态、不迁移。

        运行中也能改：运行线程每轮从库里重读任务，下一轮自然用上新要求。
        终态任务不接受改要求，否则事件流会前后矛盾。权限由上层编排判断。
        """
        task = self.get(project_id, task_id)
        if task is None:
            raise TaskError(f"任务不存在：{task_id}")
        if task.state in TERMINAL:
            raise TaskError(f"任务已结束（{task.state}），不能改要求")
        stamp = now_iso()
        sets = ["updated_at = ?"]
        values: list[Any] = [stamp]
        changed: list[str] = []
        if acceptance_criteria is not None:
            sets.append("acceptance_criteria = ?")
            values.append(normalize_criteria(acceptance_criteria))
            changed.append("acceptance_criteria")
        if dispatch_text is not None:
            sets.append("dispatch_text = ?")
            values.append(str(dispatch_text))
            changed.append("dispatch_text")
        if dispatch_mode is not None:
            sets.append("dispatch_mode = ?")
            values.append(normalize_dispatch_mode(dispatch_mode))
            changed.append("dispatch_mode")
        conn = init_db(self._db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            values.extend([project_id, task_id])
            conn.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE project_id = ? AND id = ?", values)
            conn.execute(
                """INSERT INTO events
                   (project_id, task_id, type, actor_type, actor_id, reason, payload, created_at)
                   VALUES (?, ?, 'task.revised', ?, ?, ?, ?, ?)""",
                (
                    project_id, task_id, actor_type, actor_id, reason or "改任务要求",
                    json.dumps({"fields": changed, "dispatch_mode": dispatch_mode}, ensure_ascii=False),
                    stamp,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        updated = self.get(project_id, task_id)
        if updated is None:  # pragma: no cover - 刚改完必然存在
            raise TaskError("任务改要求后消失")
        return updated

    def redirect_dispatcher(  # shortcut: 升级上移只改处理层级、不重派执行人，跨子树场景需人另行指派，何时升级见 Docs/设计/验收风险与决策.md
        self,
        *,
        project_id: str,
        task_id: str,
        new_dispatcher: str,
        reason: str,
    ) -> Task:
        """改写任务的处理层级（dispatched_by）并留审计事件，不改状态。

        复盘决定升级时由编排层调用：它已沿组织树算好目标层级，这里只做原子写入。
        目标与当前相同则什么都不做（幂等），避免根层级收到无意义通知。
        """
        conn = init_db(self._db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT dispatched_by FROM tasks WHERE project_id = ? AND id = ?",
                (project_id, task_id),
            ).fetchone()
            if row is None:
                conn.rollback()
                raise TaskError(f"任务不存在：{task_id}")
            old = row["dispatched_by"] or "commander"
            if old == new_dispatcher:
                conn.rollback()
                return self.get(project_id, task_id)  # type: ignore[return-value]
            stamp = now_iso()
            conn.execute(
                "UPDATE tasks SET dispatched_by = ?, updated_at = ? WHERE project_id = ? AND id = ?",
                (new_dispatcher, stamp, project_id, task_id),
            )
            conn.execute(
                """INSERT INTO events
                   (project_id, task_id, type, actor_type, actor_id, reason, payload, created_at)
                   VALUES (?, ?, 'task.escalated_to_superior', ?, ?, ?, ?, ?)""",
                (
                    project_id, task_id, "human", None, reason,
                    json.dumps(
                        {"from": old, "to": new_dispatcher}, ensure_ascii=False
                    ),
                    stamp,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        task = self.get(project_id, task_id)
        if task is None:  # pragma: no cover
            raise TaskError("任务改写层级后消失")
        return task

    def transition(
        self,
        *,
        project_id: str,
        task_id: str,
        target: str,
        actor_type: str,
        actor_id: str | None = None,
        reason: str = "",
        summary: str | None = None,
        artifact_paths: list[str] | None = None,
        attempt: int | None = None,
        assignee_role_id: str | None = None,
        supervision: dict[str, Any] | None = None,
    ) -> Task:
        """迁移状态并在同一事务写 task.state_changed 事件。

        校验在事务内重读当前状态后做，避免两个请求同时把 created 迁到 assigned。
        离开 supervising 的目标状态必须有 supervision 复盘结论，事件与迁移同事务。
        """
        conn = init_db(self._db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM tasks WHERE project_id = ? AND id = ?", (project_id, task_id)
            ).fetchone()
            if row is None:
                conn.rollback()
                raise TaskError(f"任务不存在：{task_id}")
            current = row["state"]
            check_transition(current, target)
            # 离开复盘必须先进过复盘：从 supervising 去 rework/assigned/escalated 必须带结论。
            # 只对「离开 supervising」设限；escalated → assigned 是人另行决定的路径，不属复盘。
            if current == SUPERVISING and target in NEEDS_SUPERVISION and not supervision:
                conn.rollback()
                raise TaskError(
                    f"任务必须先经上级复盘才能从 {current} 进入 {target}；"
                    "请在 supervising 状态提交四项复盘结论"
                )
            stamp = now_iso()
            sets = ["state = ?", "updated_at = ?"]
            values: list[Any] = [target, stamp]
            if summary is not None:
                sets.append("summary = ?")
                values.append(summary)
            if artifact_paths is not None:
                sets.append("artifact_paths = ?")
                values.append(json.dumps(artifact_paths, ensure_ascii=False))
            if attempt is not None:
                sets.append("attempt = ?")
                values.append(attempt)
            if assignee_role_id is not None:
                sets.append("assignee_role_id = ?")
                values.append(assignee_role_id)
            values.extend([project_id, task_id])
            conn.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE project_id = ? AND id = ?", values)
            # 事件带上迁移后的 summary/产物/尝试次数，光看事件流就能重建任务当前状态。
            state_row = conn.execute(
                "SELECT summary, artifact_paths, attempt, assignee_role_id "
                "FROM tasks WHERE project_id = ? AND id = ?",
                (project_id, task_id),
            ).fetchone()
            state_payload: dict[str, Any] = {
                "from": current,
                "to": target,
                "summary": state_row["summary"],
                "artifact_paths": json.loads(state_row["artifact_paths"] or "[]"),
                "attempt": int(state_row["attempt"]),
                "assignee_role_id": state_row["assignee_role_id"],
            }
            conn.execute(
                """INSERT INTO events
                   (project_id, task_id, type, actor_type, actor_id, reason, payload, created_at)
                   VALUES (?, ?, 'task.state_changed', ?, ?, ?, ?, ?)""",
                (
                    project_id,
                    task_id,
                    actor_type,
                    actor_id,
                    reason,
                    json.dumps(state_payload, ensure_ascii=False),
                    stamp,
                ),
            )
            if supervision:
                # 复盘结论与状态迁移同事务：事件流重建时不会出现「已返工但无复盘」。
                conn.execute(
                    """INSERT INTO events
                       (project_id, task_id, type, actor_type, actor_id, reason, payload, created_at)
                       VALUES (?, ?, 'supervision.reviewed', ?, ?, ?, ?, ?)""",
                    (
                        project_id,
                        task_id,
                        actor_type,
                        actor_id,
                        reason,
                        json.dumps(supervision, ensure_ascii=False),
                        stamp,
                    ),
                )
            conn.commit()
        finally:
            conn.close()
        task = self.get(project_id, task_id)
        if task is None:  # pragma: no cover
            raise TaskError("任务迁移后消失")
        return task

    def add_dependency(
        self, *, project_id: str, task_id: str, depends_on_task_id: str
    ) -> None:
        """登记依赖：两端必须同项目且真实存在，再检测环，DAG 不允许自环与间接环。

        项目隔离是信任边界：任务 id 由模型给出，不校验就可能跨项目挂边污染别人的 DAG。
        """
        if task_id == depends_on_task_id:
            raise TaskError("任务不能依赖自己")
        # 按项目查：别的项目同名 id 视为不存在，杜绝从别的 DAG 偷挂边。
        if self.get(project_id, task_id) is None:
            raise TaskError(f"任务不存在：{task_id}")
        # 查依赖任务：必须同项目存在，否则能挂上别的项目/不存在的 id。
        if self.get(project_id, depends_on_task_id) is None:
            raise TaskError(f"依赖任务不存在：{depends_on_task_id}")
        conn = init_db(self._db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            if _reaches(conn, depends_on_task_id, task_id):
                conn.rollback()
                raise TaskError("任务依赖会形成环")
            conn.execute(
                "INSERT OR IGNORE INTO task_dependencies (task_id, depends_on_task_id) VALUES (?, ?)",
                (task_id, depends_on_task_id),
            )
            conn.commit()
        finally:
            conn.close()

    def dependencies(self, task_id: str) -> list[str]:
        conn = init_db(self._db_path)
        try:
            rows = conn.execute(
                "SELECT depends_on_task_id FROM task_dependencies WHERE task_id = ? ORDER BY depends_on_task_id",
                (task_id,),
            ).fetchall()
        finally:
            conn.close()
        return [row["depends_on_task_id"] for row in rows]

    def ready(self, project_id: str) -> list[Task]:
        """依赖全部 accepted 的 assigned 任务才算就绪；这是入队条件。"""
        rows = self.list(project_id, state="assigned", limit=500)
        return [task for task in rows if self._deps_accepted(project_id, task.id)]

    def deps_ready(self, project_id: str, task_id: str) -> bool:
        """barrier 用：该任务依赖是否全部验收通过，没齐就不能开工。"""
        return self._deps_accepted(project_id, task_id)

    def _deps_accepted(self, project_id: str, task_id: str) -> bool:
        for dep_id in self.dependencies(task_id):
            dep = self.get(project_id, dep_id)
            if dep is None or dep.state != "accepted":
                return False
        return True


def _reaches(conn: sqlite3.Connection, start: str, target: str) -> bool:
    """从 start 沿依赖边能否走到 target；用于加边前的环检测。"""
    seen: set[str] = set()
    stack = [start]
    while stack:
        node = stack.pop()
        if node == target:
            return True
        if node in seen:
            continue
        seen.add(node)
        rows = conn.execute(
            "SELECT depends_on_task_id FROM task_dependencies WHERE task_id = ?", (node,)
        ).fetchall()
        stack.extend(row["depends_on_task_id"] for row in rows)
    return False


def _new_id() -> str:
    from app.domain.task import new_task_id

    return new_task_id()


def _row_to_task(row: sqlite3.Row, conn: sqlite3.Connection) -> Task:
    """行转领域对象；依赖列表用调用方的连接顺带查，避免每条任务开关两次库。

    task_dependencies 表无 project_id（任务 id 全局唯一），故只按 task_id 查；列表场景逐行查表，任务量小可接受。
    """
    deps = tuple(
        item["depends_on_task_id"]
        for item in conn.execute(
            "SELECT depends_on_task_id FROM task_dependencies WHERE task_id = ? "
            "ORDER BY depends_on_task_id",
            (row["id"],),
        ).fetchall()
    )
    return Task(
        id=row["id"],
        project_id=row["project_id"],
        title=row["title"],
        state=row["state"],
        assignee_role_id=row["assignee_role_id"],
        reviewer_role_id=row["reviewer_role_id"],
        dispatch_mode=row["dispatch_mode"] if "dispatch_mode" in row.keys() else "now",
        acceptance_criteria=row["acceptance_criteria"],
        dispatch_text=row["dispatch_text"] if "dispatch_text" in row.keys() else "",
        parent_task_id=row["parent_task_id"],
        artifact_paths=tuple(json.loads(row["artifact_paths"] or "[]")),
        summary=row["summary"],
        attempt=int(row["attempt"]),
        dispatched_by=row["dispatched_by"] if "dispatched_by" in row.keys() else "commander",
        kind=normalize_kind(row["kind"] if "kind" in row.keys() else None),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        depends_on=deps,
    )


__all__ = ["TaskStore"]
