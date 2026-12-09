"""第二批前端主链巡检 seed/清理：只操作 sqlite，参数 seed 或 clean。

seed 造：
1. pending 提案 prop_pw_batch2（改 qa 角色 mission，供「提案编辑后保存并应用」主链）。
2. 一个已有群聊 group:pwbatch2（两条消息，成员 dev/qa，标题确定），供「已有群聊追发」主链。
clean 删除上述数据并还原 qa 角色定义，保证可重复运行。
"""
import json
import shutil
import sqlite3
import sys
from pathlib import Path

DB = r"G:\Spindle\workspace\state.db"
PROJ = "demo-app"
PID = "prop_pw_batch2"
STYPE = "group:pwbatch2"
SID = "sess_pw_batch2_group"
QA_ROLE = Path(r"G:\Spindle\workspace\demo-app\.spindle\roles\qa\role.yaml")
BACKUP = Path(r"G:\Spindle\frontend\e2e\seed-batch2-qa-role.bak")
EDITED_MISSION = "批次二巡检：质检视角复核验收标准（E2E 编辑后落盘）"

conn = sqlite3.connect(DB)
conn.execute("DELETE FROM change_proposals WHERE id = ?", (PID,))
conn.execute("DELETE FROM messages WHERE session_id = ?", (SID,))
conn.execute("DELETE FROM sessions WHERE id = ?", (SID,))
if len(sys.argv) > 1 and sys.argv[1] == "seed":
    shutil.copyfile(QA_ROLE, BACKUP)
    original = QA_ROLE.read_text(encoding="utf-8")
    edited = "\n".join(
        f"mission: {EDITED_MISSION}" if line.startswith("mission:") else line
        for line in original.splitlines()
    ) + "\n"
    payload = {
        "reason": "批次二巡检：提案编辑后保存并应用",
        "files": [{"path": ".spindle/roles/qa/role.yaml", "content": original}],
    }
    conn.execute(
        "INSERT INTO change_proposals "
        "(id, project_id, type, payload, diff, status, created_by, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (
            PID, PROJ, "role_create", json.dumps(payload, ensure_ascii=False),
            "--- a/.spindle/roles/qa/role.yaml\n+++ b/.spindle/roles/qa/role.yaml\n@@ -1,3 +1,3 @@\n id: qa\n",
            "pending", "commander", "2026-12-09T00:00:00+00:00",
        ),
    )
    stamp = "2026-12-09T00:00:00+00:00"
    conn.execute(
        "INSERT INTO sessions (id, project_id, type, status, name, created_at, last_active_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (SID, PROJ, STYPE, "idle", "批次二测试群", stamp, stamp),
    )
    conn.execute(
        "INSERT INTO messages (session_id, kind, content, payload, created_at) "
        "VALUES (?,?,?,?,?)",
        (SID, "user", "种子：这是已有群聊的首条消息",
         json.dumps({"members": ["dev", "qa"]}, ensure_ascii=False), stamp),
    )
    conn.execute(
        "INSERT INTO messages (session_id, kind, content, payload, created_at) "
        "VALUES (?,?,?,?,?)",
        (SID, "assistant", "种子：已有群聊的回复，用于进入后看到历史", None, stamp),
    )
conn.commit()
conn.close()
if len(sys.argv) <= 1 or sys.argv[1] != "seed":
    if BACKUP.exists():
        shutil.copyfile(BACKUP, QA_ROLE)
        BACKUP.unlink()
    # 提案落盘会在 .spindle/runtime/backups 下留备份；这是 gitignore 的测试临时产物，清掉保证可重复。
    runtime = QA_ROLE.parent.parent.parent / "runtime"
    if runtime.is_dir():
        shutil.rmtree(runtime)
print("OK")
