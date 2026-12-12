"""递归上限失败展示 E2E 的 seed/clean。

造一条 supervising 任务，summary 带的是修复后 _escalate 写入的人话诊断
（失败原因 + 已尝试次数 + 下一步），attempt=1 表示确定性失败没有重试。
测试用它验证真实详情页把失败说明显示出来。clean 按 id 清理，保证可重复。
"""
import sqlite3
import sys

DB = r"G:\Spindle\workspace\state.db"
PID = "demo-app"
TID = "task_pw_recursion_failure"
NOW = "2026-12-12T00:00:00+00:00"
SUMMARY = (
    "执行失败（Recursion limit of 25 reached while calling tool）。"
    "这是重复性策略问题，重试不会改善，已直接上报。\n"
    "已尝试 1 次。\n"
    "下一步：请派单人复盘任务定义、人选、资源或组织，再决定返工/换人/上报。"
)


def main() -> None:
    conn = sqlite3.connect(DB)
    # 重复 seed 幂等：先清干净任务及相关事件
    conn.execute("DELETE FROM events WHERE task_id = ?", (TID,))
    conn.execute("DELETE FROM tasks WHERE id = ?", (TID,))
    if len(sys.argv) > 1 and sys.argv[1] == "seed":
        conn.execute(
            """INSERT INTO tasks
               (id, project_id, title, state, assignee_role_id, reviewer_role_id,
                acceptance_criteria, dispatch_text, dispatch_mode, dispatched_by,
                artifact_paths, summary, attempt, created_at, updated_at)
               VALUES (?, ?, ?, 'supervising', 'dev', 'qa', ?, '', 'now', 'commander',
                       '[]', ?, 1, ?, ?)""",
            (TID, PID, "递归上限失败展示巡检", "在项目根目录创建 README.md", SUMMARY, NOW, NOW),
        )
    conn.commit()
    conn.close()
    print("OK")


if __name__ == "__main__":
    main()
