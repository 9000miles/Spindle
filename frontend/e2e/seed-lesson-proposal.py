"""经验处置提案 E2E 的 seed / verify / clean。

seed:   备份 dev/MEMORY.md 与 lessons.md，插入一份待审批的经验处置提案（两条经验）。
        再插入第二份待审批提案，用于验证多提案共存。
verify: 校验提案状态 applied、编辑后原文落进 entries、role_memory 真写进 MEMORY.md、
        discard 那条没写进任何文件，打印 JSON。
clean:  恢复文件备份、删除本次插入的提案与条目编辑记录，保证可重复运行。
"""
import json
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

DB = r"G:\Spindle\workspace\state.db"
PID = "demo-app"
PROP_ID = "prop_e2e_lesson_disposal"
PROP_ID_2 = "prop_e2e_lesson_disposal_multi"
MARKER = "E2E_LESSON_PROP_20261210"
MEM = Path(r"G:\Spindle\workspace\demo-app\.spindle\roles\dev\MEMORY.md")
LESSONS = Path(r"G:\Spindle\workspace\demo-app\.spindle\lessons.md")
BAK_MEM = MEM.with_suffix(".e2e_lesson_bak")
BAK_LESSONS = LESSONS.with_suffix(".e2e_lesson_bak")
NOW = datetime.now(timezone.utc).isoformat()

action = sys.argv[1] if len(sys.argv) > 1 else "seed"
conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row


def entries_to_json(entries: list[dict]) -> str:
    """和后端 entries_to_json 对齐：payload 里的 entries 是 JSON 字符串。"""
    return json.dumps(entries, ensure_ascii=False)


def purge() -> None:
    """按提案 id 清理；edited_payload 随提案一起删。"""
    conn.execute("DELETE FROM change_proposals WHERE id IN (?, ?)", (PROP_ID, PROP_ID_2))


def make_payload(reason: str, entries: list[dict]) -> str:
    return json.dumps(
        {"reason": reason, "files": [], "entries": entries_to_json(entries)},
        ensure_ascii=False,
    )


if action == "seed":
    # 上次若异常中断留下备份，先恢复原文件再重新备份，避免备份链错乱。
    for src, bak in ((MEM, BAK_MEM), (LESSONS, BAK_LESSONS)):
        if bak.exists():
            shutil.copy2(bak, src)
            bak.unlink()
        shutil.copy2(src, bak)

    purge()
    entries = [
        {
            "candidate_id": "e2e_lesson_mem_candidate",
            "role_id": "dev",
            "task_id": "e2e_lesson_source_task",
            "target": "role_memory",
            "text": f"{MARKER}：把这条经验写进角色记忆，E2E 随后会在末尾追加核对标记再保存应用",
        },
        {
            "candidate_id": "e2e_lesson_discard_candidate",
            "role_id": "dev",
            "task_id": "e2e_lesson_source_task",
            "target": "discard",
            "text": f"{MARKER}_DISCARD：这条经验应被丢弃，不应写入任何文件",
        },
    ]
    for pid, reason in (
        (PROP_ID, f"{MARKER}：经验处置提案逐条改文字并落盘"),
        (PROP_ID_2, f"{MARKER}_MULTI：第二份待审批经验处置提案，验证多提案共存"),
    ):
        conn.execute(
            """INSERT INTO change_proposals
               (id, project_id, type, payload, diff, status, created_by, created_at)
               VALUES (?, ?, 'lesson_disposal', ?, '', 'pending', 'commander', ?)""",
            (pid, PID, make_payload(reason, entries), NOW),
        )
    conn.commit()
    print("OK seed")

elif action == "verify":
    row = conn.execute(
        "SELECT status, edited_payload FROM change_proposals WHERE id = ?", (PROP_ID,)
    ).fetchone()
    result: dict = {
        "status": row["status"] if row else None,
    }
    edited = json.loads(row["edited_payload"]) if row and row["edited_payload"] else {}
    stored = json.loads(edited.get("entries", "[]")) if edited else []
    result["entry_count"] = len(stored)
    first = stored[0] if stored else {}
    result["first_text"] = first.get("text", "")
    result["first_target"] = first.get("target", "")
    result["first_text_edited"] = "E2E已核对" in result["first_text"]
    result["memory_written"] = "E2E已核对" in MEM.read_text(encoding="utf-8")
    result["discard_absent"] = (
        f"{MARKER}_DISCARD" not in MEM.read_text(encoding="utf-8")
        and f"{MARKER}_DISCARD" not in LESSONS.read_text(encoding="utf-8")
    )
    print(json.dumps(result, ensure_ascii=False))

elif action == "clean":
    for src, bak in ((MEM, BAK_MEM), (LESSONS, BAK_LESSONS)):
        if bak.exists():
            shutil.copy2(bak, src)
            bak.unlink()
    purge()
    conn.commit()
    print("OK clean")

conn.close()
