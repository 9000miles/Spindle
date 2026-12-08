"""任务取消巡检的 seed/清理：造一个可取消的排队任务，参数 seed 或 clean。"""
import sqlite3
import sys

DB = r"G:\Spindle\workspace\state.db"
TID = "task_pw_cancel"


def main() -> None:
    conn = sqlite3.connect(DB)
    conn.execute("DELETE FROM tasks WHERE id = ?", (TID,))
    if len(sys.argv) > 1 and sys.argv[1] == "seed":
        conn.execute(
            "INSERT INTO tasks (id, project_id, title, state, assignee_role_id, "
            "acceptance_criteria, dispatch_mode, dispatched_by, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                TID, "demo-app", "巡检取消：待取消的排队任务", "created", "dev",
                "这条任务只用于验证取消链路", "queued", "commander",
                "2026-12-08T00:00:00+00:00", "2026-12-08T00:00:00+00:00",
            ),
        )
    conn.commit()
    conn.close()
    print("OK")


if __name__ == "__main__":
    main()
