"""issue #8：造一条 status=failed 的提案，验证失败页不把人导向组织页。
参数 seed 或 clean（clean 幂等，可反复跑）。
"""
import json
import sqlite3
import sys

DB = r"G:\Spindle\workspace\state.db"
PID = "prop_pw_failed"
PROJ = "demo-app"

conn = sqlite3.connect(DB)
conn.execute("DELETE FROM change_proposals WHERE id = ?", (PID,))
if len(sys.argv) > 1 and sys.argv[1] == "seed":
    payload = {
        "reason": "巡检：应用失败后应说明框架未生效",
        "files": [{"path": ".spindle/project.yaml", "content": "name: demo-app\n"}],
    }
    conn.execute(
        "INSERT INTO change_proposals "
        "(id, project_id, type, payload, diff, status, error, created_by, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (
            PID, PROJ, "framework_create", json.dumps(payload, ensure_ascii=False),
            "--- a/.spindle/project.yaml\n+++ b/.spindle/project.yaml\n@@ -1 +1 @@\n-name: old\n+name: demo-app\n",
            "failed", "模拟应用失败：文件校验未通过", "commander", "2026-12-11T00:00:00+00:00",
        ),
    )
conn.commit()
conn.close()
print("OK")
