"""M2 完整分支巡检的 seed/清理：操作 sqlite，参数 seed-branch 或 clean-branch。

seed-branch 造两条已提交任务 + 检查结论 + 经验候选：
- 一条 awaiting_human：走「确认通过 → 已验收」分支。
- 一条 awaiting_human：走「驳回 → 复盘 → 返工」分支。
clean-branch 清掉这些任务及相关数据。
"""
import sqlite3
import sys
from datetime import datetime, timezone

DB = r"G:\Spindle\workspace\state.db"
PID = "demo-app"
PREFIX = "m2pw_"
T_ACCEPT = PREFIX + "accept"
T_REJECT = PREFIX + "reject"
CID = PREFIX + "lesson"
NOW = datetime.now(timezone.utc).isoformat()

conn = sqlite3.connect(DB)
conn.execute("PRAGMA foreign_keys=ON")

# 先清干净，重复 seed 幂等
# 经验相关按候选 id 清，任务相关按两条任务 id 清。
for table, col, ids in (
    ("lesson_decisions", "candidate_id", (CID,)),
    ("lesson_candidates", "id", (CID,)),
    ("task_dependencies", "task_id", (T_ACCEPT, T_REJECT)),
    ("reviews", "task_id", (T_ACCEPT, T_REJECT)),
    ("events", "task_id", (T_ACCEPT, T_REJECT)),
    ("tasks", "id", (T_ACCEPT, T_REJECT)),
):
    marks = ",".join("?" for _ in ids)
    conn.execute(f"DELETE FROM {table} WHERE {col} IN ({marks})", ids)
conn.commit()

if len(sys.argv) > 1 and sys.argv[1] == "seed-branch":
    for tid, title in (
        (T_ACCEPT, "M2巡检：确认通过分支"),
        (T_REJECT, "M2巡检：驳回复盘返工分支"),
    ):
        conn.execute(
            """INSERT INTO tasks
               (id, project_id, title, state, assignee_role_id, reviewer_role_id,
                acceptance_criteria, dispatch_text, dispatch_mode, artifact_paths,
                summary, attempt, created_at, updated_at)
               VALUES (?, ?, ?, 'awaiting_human', 'dev', 'qa',
                       ?, '', 'now', '["docs/README.md"]', '已完成，等待人确认', 1, ?, ?)""",
            (tid, PID, title, "页面可见产出，检查结论通过", NOW, NOW),
        )
        conn.execute(
            """INSERT INTO reviews
               (project_id, task_id, passed, summary, issues, reviewer_role_id, created_at)
               VALUES (?, ?, 1, ?, '[]', 'qa', ?)""",
            (PID, tid, "巡检用检查结论：通过", NOW),
        )
        # 状态变更事件（task.state_changed）供审计；复盘硬校验不依赖它，只要状态为 supervising
        conn.execute(
            """INSERT INTO events
               (project_id, task_id, type, actor_type, actor_id, reason, payload, created_at)
               VALUES (?, ?, 'task.state_changed', 'role', 'qa', '检查通过待人确认', ?, ?)""",
            (PID, tid, '{"from":"reviewing","to":"awaiting_human"}', NOW),
        )
    # 经验候选挂在驳回任务上，返工后到经验审核页处理
    conn.execute(
        """INSERT INTO lesson_candidates
           (id, project_id, task_id, run_id, role_id, content, suggested_target, status, created_at)
           VALUES (?, ?, ?, ?, 'dev', ?, 'role_memory', 'proposed', ?)""",
        (CID, PID, T_REJECT, "run_m2pw", "M2巡检：先定验收标准再动手", NOW),
    )
    conn.commit()

print("OK")
