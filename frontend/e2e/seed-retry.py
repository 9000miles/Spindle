"""重试与上报巡检的 seed/清理：参数 seed 或 clean。

seed 造两样东西，让「运行失败」必然发生且不依赖模型输出：
1. 一条排队任务（指派给 dev，dev 要写 src/）。
2. 一把占住 src/ 的路径锁，TTL 一小时。
任务放行后拿不到写锁 → blocked → 自动重试两次（每次 30 秒）→ 上报派单人。
"""
import sqlite3
import sys
from datetime import UTC, datetime, timedelta

DB = r"G:\Spindle\workspace\state.db"
PID = "demo-app"
TID = "task_pw_retry"
HOLDER = "run_pw_retry_holder"
NOW = datetime.now(UTC).isoformat(timespec="seconds")


def main() -> None:
    conn = sqlite3.connect(DB)
    # 先把 demo-app 的锁全部清掉：历史上失败任务可能留下未过期锁，占着 src/ 会让 seed 插不进去。
    conn.execute("DELETE FROM path_locks WHERE project_id = ?", (PID,))
    for table, col in (
        ("task_dependencies", "task_id"),
        ("reviews", "task_id"),
        ("events", "task_id"),
        ("tasks", "id"),
    ):
        conn.execute(f"DELETE FROM {table} WHERE {col} = ?", (TID,))
    conn.commit()

    if len(sys.argv) > 1 and sys.argv[1] == "seed":
        conn.execute(
            """INSERT INTO tasks
               (id, project_id, title, state, assignee_role_id, reviewer_role_id,
                acceptance_criteria, dispatch_text, dispatch_mode, artifact_paths,
                summary, attempt, created_at, updated_at)
               VALUES (?, ?, ?, 'assigned', 'dev', 'lead', ?, '', 'queued', '[]', '', 1, ?, ?)""",
            (TID, PID, "巡检重试：写锁被占，必然失败", "产出 src/retry-check.txt，内容写 ok", NOW, NOW),
        )
        expires = (datetime.now(UTC) + timedelta(hours=1)).isoformat(timespec="seconds")
        conn.execute(
            """INSERT INTO path_locks
               (path, project_id, task_id, run_id, acquired_at, expires_at)
               VALUES ('src/', ?, 'task_pw_lock_holder', ?, ?, ?)""",
            (PID, HOLDER, NOW, expires),
        )
        conn.commit()
    conn.close()
    print("OK")


if __name__ == "__main__":
    main()
