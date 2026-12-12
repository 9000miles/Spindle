"""提案 diff 生成：把待写入文件与磁盘现状比对成统一 diff。

只做确定性工作，供审批页展示；不判断提案是否合理。
"""

from __future__ import annotations

import difflib
from collections.abc import Iterable
from pathlib import Path

from app.bootstrap.apply import FileChange


def _with_newline_marker(lines: Iterable[str]) -> list[str]:
    """给末尾无换行的行补标准标记，避免与下一行/下一文件头粘连（difflib 不会自动补）。"""
    result: list[str] = []
    for line in lines:
        if line.endswith("\n"):
            result.append(line)
        else:
            result.append(line + "\n")
            result.append("\\ No newline at end of file\n")
    return result


def render_diff(project_dir: Path, changes: list[FileChange]) -> str:
    """生成统一 diff；新增文件用 /dev/null 作为原侧。"""
    project_dir = project_dir.resolve()
    chunks: list[str] = []
    for change in changes:
        target = project_dir / change.path
        old = target.read_text(encoding="utf-8") if target.is_file() else ""
        old_label = change.path if old else "/dev/null"
        chunks.extend(
            _with_newline_marker(
                difflib.unified_diff(
                    old.splitlines(keepends=True),
                    change.content.splitlines(keepends=True),
                    fromfile=old_label,
                    tofile=change.path,
                    lineterm="\n",
                )
            )
        )
    return "".join(chunks)
