"""issue #16：造一条已被后端兜底改写的助手消息，验证对话页失败态渲染。

模拟真实链路的产物：模型编造了 task ID，后端落库前改写成人话并打上
payload.error = fabricated_task_id。参数 seed 或 clean（clean 幂等）。
"""
import json
import sqlite3
import sys
from datetime import datetime, timezone

DB = r"G:\Spindle\workspace\state.db"
PID = "demo-app"
MSG_MARK = "任务已创建并立即派发，ID：task_8f9e6c5d4a。⚠️ 上面这条回复里提到的任务 ID 实际并不存在（E2E-SEED-16）"
NOW = datetime.now(timezone.utc).isoformat()

conn = sqlite3.connect(DB)
row = conn.execute(
    "SELECT id FROM sessions WHERE project_id = ? AND type = 'commander' LIMIT 1", (PID,)
).fetchone()
if row is None:
    raise SystemExit("demo-app 没有 commander 会话，请先在页面打开一次对话页")
SID = row[0]
conn.execute("DELETE FROM messages WHERE session_id = ? AND content = ?", (SID, MSG_MARK))
conn.commit()

if len(sys.argv) > 1 and sys.argv[1] == "seed":
    payload = {"error": "fabricated_task_id"}
    conn.execute(
        """INSERT INTO messages
           (session_id, kind, content, payload, created_at)
           VALUES (?, 'assistant', ?, ?, ?)""",
        (SID, MSG_MARK, json.dumps(payload, ensure_ascii=False), NOW),
    )
    conn.commit()
conn.close()
print("OK")
