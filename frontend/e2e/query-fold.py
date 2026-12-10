"""E2E 辅助：查询 events 表里的折叠事件、以及 messages 表原文。

每次调用都是全新进程读 sqlite，能读到即证明折叠事件落盘、对话原文未被改动。
用法：
  python query-fold.py max              -> 当前最大 event id（整数）
  python query-fold.py folds <after>    -> id 之后的折叠事件 JSON 数组
  python query-fold.py messages <session_id> -> 该会话的 user/assistant 原文 JSON 数组
"""

import json
import sqlite3
import sys
from pathlib import Path

DB = Path(r"G:\Spindle\workspace\state.db")


def main() -> None:
    # Windows 下 stdout 默认 GBK，中文会被 Node 以 utf8 解码成乱码；强制 UTF-8。
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    action = sys.argv[1]
    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    try:
        if action == "max":
            row = conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM events").fetchone()
            print(int(row["m"]))
        elif action == "folds":
            after = int(sys.argv[2])
            rows = conn.execute(
                "SELECT id, type, session_id, run_id, payload, created_at "
                "FROM events WHERE type IN ('context.fold_started','context.folded') "
                "AND id>? ORDER BY id",
                (after,),
            ).fetchall()
            print(json.dumps([dict(row) for row in rows], ensure_ascii=False))
        elif action == "messages":
            session_id = sys.argv[2]
            rows = conn.execute(
                "SELECT id, kind, content, payload FROM messages "
                "WHERE session_id=? AND kind IN ('user','assistant') ORDER BY id",
                (session_id,),
            ).fetchall()
            print(json.dumps([dict(row) for row in rows], ensure_ascii=False))
        else:
            raise SystemExit(f"未知 action: {action}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
