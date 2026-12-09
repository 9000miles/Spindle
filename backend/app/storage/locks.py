"""写路径锁：同一路径同一时刻只允许一个运行持有。

不同角色可以并行，冲突只发生在写同一路径时。申请时按路径字典序排序，
保证多个运行互相等待时不会形成环（死锁）。锁与运行状态、事件写在同一事务里。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.core.db import init_db

# 锁的默认租期；运行期间续租，进程崩溃后过期锁会在下次申请时被清理
DEFAULT_TTL_SECONDS = 600


class LockError(RuntimeError):
    """锁相关的错误。"""


class LockTimeout(LockError):
    """等待超时仍拿不到锁；调用方应把任务标记为 blocked。"""


class PathLocks:
    """路径锁仓储；所有写操作自带事务。"""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        return init_db(self._db_path)

    def acquire(
        self,
        *,
        project_id: str,
        paths: Sequence[str],
        task_id: str | None = None,
        run_id: str | None = None,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ) -> list[str]:
        """一次性拿到全部路径锁，任一失败则整体回滚。

        按字典序排序后再申请：所有竞争者顺序一致，就不会出现 A 等 B、B 等 A。
        """
        wanted = sorted({_normalize(path) for path in paths})
        if not wanted:
            return []
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            now = _now()
            self._drop_expired(conn, now)
            for path in wanted:
                row = conn.execute(
                    "SELECT run_id FROM path_locks WHERE project_id = ? AND path = ?",
                    (project_id, path),
                ).fetchone()
                if row is not None and row["run_id"] != run_id:
                    conn.rollback()
                    raise LockTimeout(f"路径 {path} 正被其他运行占用")
            expires = (datetime.now(UTC) + timedelta(seconds=ttl_seconds)).isoformat(
                timespec="seconds"
            )
            for path in wanted:
                conn.execute(
                    """INSERT INTO path_locks
                       (project_id, path, task_id, run_id, acquired_at, expires_at)
                       VALUES (?, ?, ?, ?, ?, ?)
                       ON CONFLICT(project_id, path) DO UPDATE SET
                         task_id=excluded.task_id,
                         run_id=excluded.run_id,
                         acquired_at=excluded.acquired_at,
                         expires_at=excluded.expires_at""",
                    (project_id, path, task_id, run_id, now, expires),
                )
            conn.commit()
            return wanted
        finally:
            conn.close()

    def renew(self, run_id: str, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> None:
        """续租：长任务运行期间定期调用，避免锁提前过期被别人抢走。"""
        conn = self._connect()
        try:
            expires = (datetime.now(UTC) + timedelta(seconds=ttl_seconds)).isoformat(
                timespec="seconds"
            )
            cursor = conn.execute(
                "UPDATE path_locks SET expires_at = ? WHERE run_id = ?", (expires, run_id)
            )
            conn.commit()
            if cursor.rowcount == 0:
                # 锁已过期/被回收：续租失败必须让运行停下，不能继续无锁写入
                raise LockError(f"运行 {run_id} 的锁已失效，无法续租")
        finally:
            conn.close()

    def renew_loop(
        self, run_id: str, *, stop: Callable[[], bool], interval: float = DEFAULT_TTL_SECONDS / 3
    ) -> None:
        """后台续租循环：每 interval 秒续一次，stop 置位后退出。

        shortcut: 仅续租，无法中断正在跑的模型调用；锁被别人抢走时本轮写入可能仍继续，
        要彻底阻止需给 executor 加协作式取消点，届时再升级。
        """
        import time

        while not stop():
            time.sleep(interval)
            if stop():
                break
            try:
                self.renew(run_id)
            except (LockError, sqlite3.Error):
                break  # 锁已失效，停续租；运行结束的终态检查会丢弃结果

    def release(self, run_id: str) -> int:
        """释放该运行持有的全部锁；返回释放数量。"""
        conn = self._connect()
        try:
            cursor = conn.execute("DELETE FROM path_locks WHERE run_id = ?", (run_id,))
            conn.commit()
            return cursor.rowcount
        finally:
            conn.close()

    def clear_all(self) -> None:
        """进程启动时清空全部锁：重启后上进程的线程已不存在，残留锁只会误挡新任务。

        仅限启动路径调用；运行期调用会让正在跑的任务失去锁保护。
        """
        conn = self._connect()
        try:
            conn.execute("DELETE FROM path_locks")
            conn.commit()
        finally:
            conn.close()

    def held(self, project_id: str) -> list[dict[str, str]]:
        """当前持有的锁，用于任务页展示「谁在等谁」。"""
        conn = self._connect()
        try:
            self._drop_expired(conn, _now())
            conn.commit()
            rows = conn.execute(
                "SELECT path, task_id, run_id, acquired_at, expires_at FROM path_locks "
                "WHERE project_id = ? ORDER BY path",
                (project_id,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    @staticmethod
    def _drop_expired(conn: sqlite3.Connection, now: str) -> None:
        conn.execute("DELETE FROM path_locks WHERE expires_at <= ?", (now,))


def _normalize(path: str) -> str:
    """统一成正斜杠小写，避免 Windows 上同一路径两种写法抢不到同一把锁。"""
    cleaned = path.replace("\\", "/").strip()
    if not cleaned or cleaned.startswith("/") or ".." in cleaned.split("/"):
        raise LockError(f"锁路径必须是项目内的相对路径：{path}")
    return cleaned.lower()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


__all__ = ["DEFAULT_TTL_SECONDS", "LockError", "LockTimeout", "PathLocks"]