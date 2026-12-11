"""issue #10：造一条带多份提案 id 的助手消息，验证气泡逐个给入口。
参数 seed 或 clean（clean 幂等，可反复跑）。
"""
import json
import sqlite3
import sys
from datetime import datetime, timezone

DB = r"G:\Spindle\workspace\state.db"
PID = "demo-app"
MSG_MARK = "本轮设计了 4 份提案。"
NOW = datetime.now(timezone.utc).isoformat()
IDS = ["prop_pw_multi_1", "prop_pw_multi_2", "prop_pw_multi_3", "prop_pw_multi_4"]

conn = sqlite3.connect(DB)
# demo-app 已有 commander 会话（唯一约束），复用它；只清掉本 seed 造的那条消息。
row = conn.execute(
    "SELECT id FROM sessions WHERE project_id = ? AND type = 'commander' LIMIT 1", (PID,)
).fetchone()
if row is None:
    raise SystemExit("demo-app 没有 commander 会话，请先在页面打开一次对话页")
SID = row[0]
conn.execute("DELETE FROM messages WHERE session_id = ? AND content = ?", (SID, MSG_MARK))
conn.commit()

if len(sys.argv) > 1 and sys.argv[1] == "seed":
    payload = {"proposal_ids": IDS, "proposal_id": IDS[0]}
    conn.execute(
        """INSERT INTO messages
           (session_id, kind, content, payload, created_at)
           VALUES (?, 'assistant', ?, ?, ?)""",
        (SID, MSG_MARK, json.dumps(payload, ensure_ascii=False), NOW),
    )
    conn.commit()
conn.close()
print("OK")
