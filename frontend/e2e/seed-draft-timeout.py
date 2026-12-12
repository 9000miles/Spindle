"""「复盘草案生成超时」E2E 的 seed/clean。

造一条 supervising 状态的任务，让详情页出现「生成复盘草案」按钮；
clean 按 id 删除任务及相关事件，保证可重复。
"""
import sqlite3
import sys

DB = r"G:\Spindle\workspace\state.db"
PID = "demo-app"
TID = "task_pw_draft_timeout"
NOW = "2026-12-10T00:00:00+00:00"


def main() -> None:
    conn = sqlite3.connect(DB)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("DELETE FROM events WHERE task_id = ?", (TID,))
    conn.execute("DELETE FROM tasks WHERE id = ?", (TID,))

    if len(sys.argv) > 1 and sys.argv[1] == "seed":
        conn.execute(
            """INSERT INTO tasks
               (id, project_id, title, state, assignee_role_id, reviewer_role_id,
                acceptance_criteria, dispatch_text, dispatch_mode, dispatched_by,
                summary, attempt, created_at, updated_at)
               VALUES (?, ?, ?, 'supervising', 'dev', 'qa', ?, '', 'now', 'lead', ?, 1, ?, ?)""",
            (
                TID,
                PID,
                "草案超时验证",
                "生成复盘草案超时后按钮必须恢复",
                "执行摘要：验证草案接口超时时前端可恢复",
                NOW,
                NOW,
            ),
        )

    conn.commit()
    conn.close()
    print("OK")


if __name__ == "__main__":
    main()
