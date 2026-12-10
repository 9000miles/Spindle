"""经验处置提案的确定性落盘：人确认后原样追加，模型不参与改写。

只追加、不去重写、不覆盖；写前整体备份，写入用同目录临时文件 + os.replace。
"""

from __future__ import annotations

from pathlib import Path

from app.bootstrap.apply import _atomic_write, _backup
from app.bootstrap.schema import MEMORY_FILE, SPINDLE_DIR
from app.domain.lesson import TARGET_DISCARD, TARGET_PROJECT_LESSON
from app.domain.proposal import LessonEntry, ProposalError


def apply_lesson_disposal(
    project_dir: Path, entries: tuple[LessonEntry, ...]
) -> list[str]:
    """把已确认的条目按去向追加到文件，返回实际写入的相对路径列表。"""
    project_dir = project_dir.resolve()
    spindle_dir = project_dir / SPINDLE_DIR
    # 先全量校验再落盘：任何一条非法都不许写半个提案
    targets: list[tuple[str, str]] = []
    for entry in entries:
        entry.validate()
        target = _target_path(entry, project_dir, spindle_dir)
        if target is None:
            continue
        targets.append((target, entry.text.strip()))

    seen_texts: set[str] = set()
    to_write: list[tuple[str, str]] = []
    for relative, text in targets:
        if text in seen_texts:
            continue
        seen_texts.add(text)
        path = (project_dir / relative).resolve()
        existing = path.read_text(encoding="utf-8") if path.is_file() else ""
        if f"- {text}" in existing:
            continue
        to_write.append((relative, existing.rstrip() + f"\n- {text}\n"))
    if not to_write:
        return []

    if spindle_dir.is_dir():
        _backup(project_dir)
    written: list[str] = []
    for relative, content in to_write:
        target = (project_dir / relative).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(target, content)
        written.append(relative)
    return written


def _target_path(
    entry: LessonEntry, project_dir: Path, spindle_dir: Path
) -> str | None:
    """把一条经验映射到相对路径；discard 返回 None，越界角色 id 直接拒绝。"""
    if entry.target == TARGET_DISCARD:
        return None
    if entry.target == TARGET_PROJECT_LESSON:
        return f"{SPINDLE_DIR}/lessons.md"
    # shortcut: 只挡路径分隔符/上跳/隐藏目录，role_id 白名单由框架加载时再校验
    role_id = entry.role_id.strip()
    if not role_id or role_id.startswith(".") or "/" in role_id or "\\" in role_id or ".." in role_id:
        raise ProposalError(f"非法角色 id：{entry.role_id}")
    relative = f"{SPINDLE_DIR}/roles/{role_id}/{MEMORY_FILE}"
    target = (project_dir / relative).resolve()
    if not target.is_relative_to(spindle_dir.resolve()):
        raise ProposalError(f"经验落盘路径越界：{relative}")
    return relative


__all__ = ["apply_lesson_disposal"]
