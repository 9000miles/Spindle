"""验收门禁 E2E 的 seed/clean。

造一条门禁打回后的 supervising 任务：执行角色申报产物 src/hello.txt（任务要求
项目根目录 hello.txt），检查角色口头判通过但核对路径有问题，编排层门禁确定性
打回，reviews 行落库为 passed=0 + 门禁 issues。真实页面据此验证上级复盘面板
能把门禁原因显示成人话（可读、可据此返工）。门禁确定性逻辑由 test_review.py
的门禁单测覆盖，这里只负责构造落库结果。clean 按任务 id 清理，保证可重复。
"""
import json
import sqlite3
import sys

DB = r"G:\Spindle\workspace\state.db"
PID = "demo-app"
TID = "task_pw_review_gate"
NOW = "2026-12-12T00:00:00+00:00"
GATE_SUMMARY = "验收门禁未通过（检查角色判通过）"
GATE_ISSUES = [
    "检查角色未核对执行产物：hello.txt",
    "检查角色核对的产物路径不存在：src/hello.txt",
]


def main() -> None:
    conn = sqlite3.connect(DB)
    conn.execute("PRAGMA foreign_keys=ON")
    # 重复 seed 幂等：先按任务 id 清干净
    for table, col in (("reviews", "task_id"), ("events", "task_id"), ("tasks", "id")):
        conn.execute(f"DELETE FROM {table} WHERE {col} = ?", (TID,))
    if len(sys.argv) > 1 and sys.argv[1] == "seed":
        conn.execute(
            """INSERT INTO tasks
               (id, project_id, title, state, assignee_role_id, reviewer_role_id,
                acceptance_criteria, dispatch_text, dispatch_mode, dispatched_by,
                artifact_paths, summary, attempt, created_at, updated_at)
               VALUES (?, ?, ?, 'supervising', 'dev', 'qa', ?, '', 'now', 'commander',
                       '["src/hello.txt"]', ?, 1, ?, ?)""",
            (
                TID,
                PID,
                "验收门禁巡检：根目录建 hello.txt",
                "在项目根目录创建 hello.txt，内容为 hello",
                "执行完成，已写 src/hello.txt",
                NOW,
                NOW,
            ),
        )
        conn.execute(
            """INSERT INTO reviews
               (project_id, task_id, passed, summary, issues, checked_artifacts,
                reviewer_role_id, created_at)
               VALUES (?, ?, 0, ?, ?, ?, 'qa', ?)""",
            (
                PID,
                TID,
                GATE_SUMMARY,
                json.dumps(GATE_ISSUES, ensure_ascii=False),
                '["src/hello.txt"]',
                NOW,
            ),
        )
    conn.commit()
    conn.close()
    print("OK")


if __name__ == "__main__":
    main()
