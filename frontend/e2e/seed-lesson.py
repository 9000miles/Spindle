"""经验审核巡检的 seed/清理：操作 sqlite，参数 seed 或 clean。"""
import sqlite3
import sys

DB = r"G:\Spindle\workspace\state.db"
CID = "lesson_pw_audit"

conn = sqlite3.connect(DB)
conn.execute("DELETE FROM lesson_decisions WHERE candidate_id = ?", (CID,))
conn.execute("DELETE FROM lesson_candidates WHERE id = ?", (CID,))
if len(sys.argv) > 1 and sys.argv[1] == "seed":
    conn.execute(
        "INSERT INTO lesson_candidates "
        "(id,project_id,task_id,run_id,role_id,content,suggested_target,status,created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (CID, "demo-app", "task_3218cce0d68f", "run_pw_audit", "dev",
         "巡检：先写验收标准再编码", "role_memory", "proposed", "2026-12-08T00:00:00+00:00"),
    )
conn.commit()
conn.close()
print("OK")
