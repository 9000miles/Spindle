"""执行时机四档 + 任务页改造的 seed/清理：造覆盖各状态与派活时机的任务。"""
import sqlite3
import sys

DB = r"G:\Spindle\workspace\state.db"
PREFIX = "task_pw_disp_"

# (后缀, 标题, 状态, 派活时机)
ROWS = [
    ("now", "派活时机验收入队首任务", "running", "now"),
    ("pig", "派活时机验收捎带任务", "assigned", "piggyback"),
    ("queue", "派活时机验收排队任务", "assigned", "queued"),
    ("remember", "派活时机验收记着任务", "assigned", "remember"),
    ("human", "派活时机验收待人确认任务", "awaiting_human", "now"),
    ("done", "派活时机验收已验收任务", "accepted", "now"),
    ("cancel", "派活时机验收已取消任务", "cancelled", "now"),
    ("escal", "派活时机验收已上报任务", "escalated", "now"),
    ("rework", "派活时机验收返工任务", "rework", "now"),
]


def main() -> None:
    conn = sqlite3.connect(DB)
    conn.execute("DELETE FROM tasks WHERE id LIKE ?", (PREFIX + "%",))
    if len(sys.argv) > 1 and sys.argv[1] == "seed":
        for suffix, title, state, dispatch in ROWS:
            conn.execute(
                "INSERT INTO tasks (id, project_id, title, state, assignee_role_id, "
                "acceptance_criteria, dispatch_mode, dispatched_by, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    PREFIX + suffix, "demo-app", title, state, "dev",
                    "这条任务只用于验收派活时机与任务页展示", dispatch, "commander",
                    "2026-12-09T00:00:00+00:00", "2026-12-09T00:00:00+00:00",
                ),
            )
    conn.commit()
    conn.close()
    print("OK")


if __name__ == "__main__":
    main()
