"""issue #9：造一条 error 为多条重复拼接的 failed 提案，验证展示层去重分行。
参数 seed 或 clean（clean 幂等，可反复跑）。
"""
import json
import sqlite3
import sys

DB = r"G:\Spindle\workspace\state.db"
PID = "prop_pw_dedup"
PROJ = "demo-app"
# 模拟后端旧行为：4 个角色缺 role.yaml，文案完全相同、用「；」拼成一长串。
ERROR = "；".join(["缺少 role.yaml"] * 4)

conn = sqlite3.connect(DB)
conn.execute("DELETE FROM change_proposals WHERE id = ?", (PID,))
if len(sys.argv) > 1 and sys.argv[1] == "seed":
    payload = {
        "reason": "巡检：应用失败错误信息去重分行",
        "files": [{"path": ".spindle/project.yaml", "content": "name: demo-app\n"}],
    }
    conn.execute(
        "INSERT INTO change_proposals "
        "(id, project_id, type, payload, diff, status, error, created_by, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (
            PID, PROJ, "framework_create", json.dumps(payload, ensure_ascii=False),
            "--- a/x\n+++ b/y\n@@ -1 +1 @@\n-old\n+new\n",
            "failed", ERROR, "commander", "2026-12-11T00:00:00+00:00",
        ),
    )
conn.commit()
conn.close()
print("OK")
