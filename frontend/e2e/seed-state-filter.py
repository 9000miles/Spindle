"""任务列表状态筛选 E2E 的 seed/清理：seed 造一条已验收、一条已取消任务。

参数 seed / clean；按固定 id 先清后插，保证可重复运行。
"""
import sqlite3
import sys
from datetime import datetime, timezone

DB = r"G:\Spindle\workspace\state.db"
PID = "demo-app"
PREFIX = "filterpw_"
T_ACCEPT = PREFIX + "accept"
T_CANCEL = PREFIX + "cancel"
NOW = datetime.now(timezone.utc).isoformat()

conn = sqlite3.connect(DB)
conn.execute("PRAGMA foreign_keys=ON")

# 先清干净，重复 seed 幂等：只动本用例自己的两张任务及相关数据。
for table, col in (
    ("task_dependencies", "task_id"),
    ("reviews", "task_id"),
    ("events", "task_id"),
    ("tasks", "id"),
):
    conn.execute(f"DELETE FROM {table} WHERE {col} IN (?, ?)", (T_ACCEPT, T_CANCEL))
conn.commit()

if len(sys.argv) > 1 and sys.argv[1] == "seed":
    for tid, title, state in (
        (T_ACCEPT, "筛选巡检：已验收任务", "accepted"),
        (T_CANCEL, "筛选巡检：已取消任务", "cancelled"),
    ):
        conn.execute(
            """INSERT INTO tasks
               (id, project_id, title, state, assignee_role_id, reviewer_role_id,
                acceptance_criteria, dispatch_text, dispatch_mode, artifact_paths,
                summary, attempt, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'dev', 'qa', ?, '', 'now', '[]', '', 1, ?, ?)""",
            (tid, PID, title, state, "筛选巡检用任务", NOW, NOW),
        )
    conn.commit()

print("OK")
