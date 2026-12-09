"""方案A记忆更新调度链路 E2E 的 seed / verify / clean。

seed:   备份 dev/MEMORY.md，插入一条 role_memory 经验候选（带唯一内容）。
verify: 审核后校验决策、memory_update 任务、事件与 MEMORY.md 真实变化，打印 JSON。
clean:  恢复 MEMORY.md 备份并清理本次产生的任务/事件/候选/决策，保证可重复运行。
"""
import json
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

DB = r"G:\Spindle\workspace\state.db"
PID = "demo-app"
CID = "e2e_mem_dispatch_candidate"
MEM = Path(r"G:\Spindle\workspace\demo-app\.spindle\roles\dev\MEMORY.md")
BAK = MEM.with_suffix(".e2e_bak")
MARKER = "E2E_MEM_DISPATCH_20261209"
NOW = datetime.now(timezone.utc).isoformat()

action = sys.argv[1] if len(sys.argv) > 1 else "seed"
conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row


def purge() -> None:
    """按候选 id 清理决策与候选；memory_update 任务按经验原文里的唯一标记清理。"""
    conn.execute("DELETE FROM lesson_decisions WHERE candidate_id = ?", (CID,))
    conn.execute("DELETE FROM lesson_candidates WHERE id = ?", (CID,))
    # 方案A把经验原文存进 dispatch_text，任务 id 自动生成，按唯一标记反查任务再清事件。
    task_ids = [r[0] for r in conn.execute(
        "SELECT id FROM tasks WHERE dispatch_text LIKE ?", (f"%{MARKER}%",)
    )]
    for tid in task_ids:
        conn.execute("DELETE FROM events WHERE task_id = ?", (tid,))
        conn.execute("DELETE FROM tasks WHERE id = ?", (tid,))


if action == "seed":
    # 上次若异常中断留下备份，先恢复原文件再重新备份，避免备份链错乱。
    if BAK.exists():
        shutil.copy2(BAK, MEM)
        BAK.unlink()
    shutil.copy2(MEM, BAK)
    purge()
    conn.execute(
        """INSERT INTO lesson_candidates
           (id, project_id, task_id, run_id, role_id, content, suggested_target, status, created_at)
           VALUES (?, ?, ?, ?, 'dev', ?, 'role_memory', 'proposed', ?)""",
        (CID, PID, "e2e_mem_source_task", "e2e_mem_source_run",
         f"巡检方案A：把标记 {MARKER} 作为可复用经验写进角色记忆，验证记忆更新走调度器链路", NOW),
    )
    conn.commit()
    print("OK seed")

elif action == "verify":
    result: dict = {"candidate": CID}
    row = conn.execute(
        "SELECT applied_run_id, target FROM lesson_decisions WHERE candidate_id = ?", (CID,)
    ).fetchone()
    result["decided"] = row is not None
    result["applied_run_id"] = row["applied_run_id"] if row else None
    result["target"] = row["target"] if row else None

    task = conn.execute(
        "SELECT id, state, kind FROM tasks WHERE kind='memory_update' AND dispatch_text LIKE ? "
        "ORDER BY created_at DESC LIMIT 1", (f"%{MARKER}%",)
    ).fetchone()
    result["task_kind"] = task["kind"] if task else None
    result["task_state"] = task["state"] if task else None
    result["task_id"] = task["id"] if task else None

    if task:
        # chat.publish 落库不写 task_id 列，只在 payload 里；按 payload.task_id 查事件。
        types = [r[0] for r in conn.execute(
            "SELECT type FROM events WHERE json_extract(payload, '$.task_id') = ? "
            "OR task_id = ?", (task["id"], task["id"])
        )]
        result["has_started"] = "task.started" in types
        result["has_accepted"] = "task.accepted" in types
        result["event_types"] = types
    else:
        result["has_started"] = False
        result["has_accepted"] = False
        result["event_types"] = []

    result["memory_changed"] = BAK.exists() and MEM.read_text(encoding="utf-8") != BAK.read_text(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))

elif action == "clean":
    if BAK.exists():
        shutil.copy2(BAK, MEM)
        BAK.unlink()
    purge()
    conn.commit()
    print("OK clean")

conn.close()
