"""「复盘决定升级上移一级」E2E 的 seed/clean。

造一条 supervising 状态、dispatched_by='dev' 的任务，并带上 supervision.reviewed
前置事件：demo-app 组织树里 dev 的汇报对象是 lead（总指挥），确认「上报」后
应上移一级变成 dispatched_by='lead'。clean 按 id 前缀删除任务及相关事件，保证可重复。
"""
import json
import sqlite3
import sys

DB = r"G:\Spindle\workspace\state.db"
PID = "demo-app"
PREFIX = "task_pw_escalation_"
TID = PREFIX + "dev_to_lead"
NOW = "2026-12-10T00:00:00+00:00"


def main() -> None:
    conn = sqlite3.connect(DB)
    conn.execute("PRAGMA foreign_keys=ON")
    # 先清干净，重复 seed 幂等
    conn.execute("DELETE FROM events WHERE task_id = ?", (TID,))
    conn.execute("DELETE FROM tasks WHERE id = ?", (TID,))

    if len(sys.argv) > 1 and sys.argv[1] == "seed":
        conn.execute(
            """INSERT INTO tasks
               (id, project_id, title, state, assignee_role_id, reviewer_role_id,
                acceptance_criteria, dispatch_text, dispatch_mode, dispatched_by,
                summary, attempt, created_at, updated_at)
               VALUES (?, ?, ?, 'supervising', 'dev', 'qa', ?, '', 'now', 'dev', ?, 1, ?, ?)""",
            (
                TID,
                PID,
                "升级上移验证-dev升总指挥",
                "检查未通过，验证复盘决定上报后沿组织树上移一级",
                "执行摘要：任务已完成但验收标准写得太粗，需上级接手明确标准",
                NOW,
                NOW,
            ),
        )
        # 详情页复盘区展示「已确认的复盘」，同时是「离开 supervising 必须先进过复盘」的证据。
        # transition 的硬校验靠本次调用带的 supervision 参数，历史事件供人核对与审计。
        conn.execute(
            """INSERT INTO events
               (project_id, task_id, type, actor_type, actor_id, reason, payload, created_at)
               VALUES (?, ?, 'supervision.reviewed', 'role', 'qa', '前置复盘：检查不通过，需上级接手', ?, ?)""",
            (
                PID,
                TID,
                json.dumps(
                    {
                        "task_definition": "任务定义清楚，但验收标准需细化",
                        "assignment": "指派合适",
                        "support": "支持到位",
                        "organization": "组织无需调整",
                        "conclusion": "前置复盘：dev 处理不了，需上报总指挥",
                        "decision": "escalated",
                    },
                    ensure_ascii=False,
                ),
                NOW,
            ),
        )

    conn.commit()
    conn.close()
    print("OK")


if __name__ == "__main__":
    main()
