"""依赖屏障页面验收的 seed/清理：造一对上下游任务，下游 depends_on 上游。

seed 造：上游 accepted、下游 assigned 且挂依赖边；clean 清掉这些任务与边。
"""
import sqlite3
import sys
from datetime import datetime, timezone

DB = r"G:\Spindle\workspace\state.db"
PID = "demo-app"
P_UP = "pw_dep_upstream"
P_DOWN = "pw_dep_downstream"
NOW = datetime.now(timezone.utc).isoformat()

conn = sqlite3.connect(DB)

# 幂等：按两条任务 id 清干净，连带清掉后端重启后可能残留的锁。
for table, col in (
    ("task_dependencies", "task_id"),
    ("task_dependencies", "depends_on_task_id"),
    ("events", "task_id"),
    ("reviews", "task_id"),
    ("tasks", "id"),
    ("path_locks", "task_id"),
):
    conn.execute(f"DELETE FROM {table} WHERE {col} IN (?,?)", (P_UP, P_DOWN))
conn.commit()

if len(sys.argv) > 1 and sys.argv[1] == "seed":
    for tid, title, state in (
        (P_UP, "依赖验收：上游任务", "accepted"),
        (P_DOWN, "依赖验收：下游任务", "assigned"),
    ):
        conn.execute(
            """INSERT INTO tasks
               (id, project_id, title, state, assignee_role_id, reviewer_role_id,
                acceptance_criteria, dispatch_text, dispatch_mode, artifact_paths,
                summary, attempt, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'dev', 'qa', ?, '', 'queued', '[]', '', 1, ?, ?)""",
            (tid, PID, title, state, "页面验收依赖屏障", NOW, NOW),
        )
    # 下游依赖上游：依赖已 accepted，下游满足放行条件。
    conn.execute(
        "INSERT INTO task_dependencies (task_id, depends_on_task_id) VALUES (?, ?)",
        (P_DOWN, P_UP),
    )
    conn.commit()

conn.close()
print("OK")
