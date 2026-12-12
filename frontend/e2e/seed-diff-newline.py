"""提案 diff 换行标记 E2E 的清理：按 reason 删除巡检提案，保证可重复。"""
import sqlite3

DB = r"G:\Spindle\workspace\state.db"
REASON = "E2E-diff-newline-marker"

conn = sqlite3.connect(DB)
conn.execute("DELETE FROM change_proposals WHERE payload LIKE ?", (f"%{REASON}%",))
conn.commit()
print("OK")
