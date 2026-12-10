"""「当前处理层级」E2E 的 seed/clean：造两条任务，覆盖 dispatched_by 两种取值。

- role 任务：dispatched_by='dev'（demo-app 中 dev 角色 title 为「开发」），
  验证页面把角色 id 映射成组织里的角色名。
- commander 任务：dispatched_by='commander'，验证页面显示「总指挥」。
clean 按 id 前缀删除，保证可重复运行。
"""
import sqlite3
import sys

DB = r"G:\Spindle\workspace\state.db"
PREFIX = "task_pw_handling_level_"

ROWS = [
    # (id, dispatched_by)
    (PREFIX + "role", "dev"),
    (PREFIX + "commander", "commander"),
]


def main() -> None:
    conn = sqlite3.connect(DB)
    conn.execute("DELETE FROM tasks WHERE id LIKE ?", (PREFIX + "%",))
    if len(sys.argv) > 1 and sys.argv[1] == "seed":
        for tid, dispatched_by in ROWS:
            conn.execute(
                "INSERT INTO tasks (id, project_id, title, state, assignee_role_id, "
                "acceptance_criteria, dispatch_mode, dispatched_by, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    tid, "demo-app", "当前处理层级验证-" + dispatched_by, "assigned",
                    "dev", "这条任务只用于验收任务详情页的当前处理层级展示",
                    "now", dispatched_by,
                    "2026-12-10T00:00:00+00:00", "2026-12-10T00:00:00+00:00",
                ),
            )
    conn.commit()
    conn.close()
    print("OK")


if __name__ == "__main__":
    main()
