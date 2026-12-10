"""E2E 辅助：从独立进程查询 events 表里的 model.usage 事件。

每次调用都是全新进程读 sqlite 文件，能读到即证明用量落盘（进程重启后仍在），
不是内存账本。用法：
  python query-usage.py max          -> 当前最大 model.usage id（整数）
  python query-usage.py after <id>   -> id 之后的所有 usage 事件 JSON 数组
"""

import json
import sqlite3
import sys
from pathlib import Path

DB = Path(r"G:\Spindle\workspace\state.db")


def main() -> None:
    action = sys.argv[1]
    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    try:
        if action == "max":
            row = conn.execute(
                "SELECT COALESCE(MAX(id), 0) AS m FROM events WHERE type='model.usage'"
            ).fetchone()
            print(int(row["m"]))
        elif action == "after":
            after = int(sys.argv[2])
            rows = conn.execute(
                "SELECT id, project_id, session_id, role_id, task_id, "
                "tokens_in, tokens_out, cache_read_tokens, cache_write_tokens, "
                "payload, created_at "
                "FROM events WHERE type='model.usage' AND id>? ORDER BY id",
                (after,),
            ).fetchall()
            print(json.dumps([dict(row) for row in rows], ensure_ascii=False))
        else:
            raise SystemExit(f"未知 action: {action}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
