"""提案 diff 生成：把待写入文件与磁盘现状比对成统一 diff。

只做确定性工作，供审批页展示；不判断提案是否合理。
"""

from __future__ import annotations

import difflib
from pathlib import Path

from app.bootstrap.apply import FileChange


def render_diff(project_dir: Path, changes: list[FileChange]) -> str:
    """生成统一 diff；新增文件用 /dev/null 作为原侧。"""
    project_dir = project_dir.resolve()
    chunks: list[str] = []
    for change in changes:
        target = project_dir / change.path
        old = target.read_text(encoding="utf-8") if target.is_file() else ""
        old_label = change.path if old else "/dev/null"
        chunks.extend(
            difflib.unified_diff(
                old.splitlines(keepends=True),
                change.content.splitlines(keepends=True),
                fromfile=old_label,
                tofile=change.path,
                lineterm="\n",
            )
        )
    return "".join(chunks)
