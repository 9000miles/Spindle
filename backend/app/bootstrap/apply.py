"""框架文件的原子写入：备份 → 临时文件 → 校验 → 按文件替换。

只做确定性工作。任何一步失败都保持原文件不变，绝不整体替换项目目录。
"""

from __future__ import annotations

import datetime as dt
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.bootstrap.schema import (
    FRAMEWORK_INVALID,
    FRAMEWORK_VALID,
    SPINDLE_DIR,
    FrameworkError,
    check_framework,
    load_framework,
)

BACKUP_ROOT = "runtime/backups"


@dataclass(frozen=True)
class FileChange:
    """一个待写入的框架文件。path 是相对项目根的 POSIX 路径。"""

    path: str
    content: str

    @property
    def is_framework_file(self) -> bool:
        """只有 .spindle/ 与 .gitignore 允许被写，其余一律拒绝。"""
        return self.path.startswith(f"{SPINDLE_DIR}/") or self.path == ".gitignore"


def apply_changes(project_dir: Path, changes: list[FileChange]) -> list[str]:
    """按文件原子应用；返回实际写入的相对路径。

    先在同结构的临时目录里预演一次写入与校验，只有结果合法才碰真实目录：
    否则修复提案一旦写错，就会把本来能用的框架写成 invalid。
    """
    if not changes:
        raise FrameworkError(["提案没有任何文件变更"])

    project_dir = project_dir.resolve()
    _validate_targets(project_dir, changes)
    _rehearse(project_dir, changes)  # 应用只要不把框架弄成 invalid 即可

    # 修复已有框架时先整体备份，出问题能人工回退
    if (project_dir / SPINDLE_DIR).is_dir():
        _backup(project_dir)

    written: list[str] = []
    for change in changes:
        target = (project_dir / change.path).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(target, change.content)
        written.append(change.path)
    return written


def validate_proposal(project_dir: Path, changes: list[FileChange]) -> None:
    """入库前预检：模拟应用后框架必须完整有效，坏提案当场挡住。

    与 apply 复用同一套 rehearsal：差别只在验收标准——入库要 valid（不能留半套），
    应用只要不 invalid（允许缺角色的增量修复）。
    """
    if not changes:
        raise FrameworkError(["提案没有任何文件变更"])
    _validate_targets(project_dir, changes)
    _rehearse(project_dir, changes, require_valid=True)


def _rehearse(
    project_dir: Path, changes: list[FileChange], *, require_valid: bool = False
) -> None:
    """在临时目录里复制现有框架、写入变更并校验；不合法就抛错，真实目录不动。"""
    with tempfile.TemporaryDirectory(prefix="spindle-rehearse-") as tmp:
        stage = Path(tmp) / "project"
        stage.mkdir()
        current = project_dir / SPINDLE_DIR
        if current.is_dir():
            shutil.copytree(current, stage / SPINDLE_DIR, ignore=_skip_runtime(current))

        for change in changes:
            target = stage / change.path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(change.content, encoding="utf-8", newline="\n")

        status, errors = check_framework(stage)
        if status == FRAMEWORK_INVALID or (require_valid and status != FRAMEWORK_VALID):
            if not errors:
                errors = ["应用后框架不完整（缺少必要的框架文件）"]
            prefix = "提案入库校验失败：" if require_valid else "提案应用后会校验失败："
            raise FrameworkError([f"{prefix}{err}" for err in errors])


def _skip_runtime(spindle_dir: Path):
    """备份目录就在 .spindle/runtime 里，复制时跳过，避免自我递归。"""

    def ignore(directory: str, names: list[str]) -> set[str]:
        return {"runtime"} if Path(directory) == spindle_dir else set()

    return ignore


def _validate_targets(project_dir: Path, changes: list[FileChange]) -> None:
    """拒绝越界路径与重复文件，避免提案写到项目之外。"""
    seen: set[str] = set()
    for change in changes:
        if not change.is_framework_file:
            raise FrameworkError([f"不允许写入 {change.path}，框架文件只能是 .spindle/ 或 .gitignore"])
        if change.path in seen:
            raise FrameworkError([f"提案中 {change.path} 重复"])
        seen.add(change.path)

        target = (project_dir / change.path).resolve()
        if not target.is_relative_to(project_dir):
            raise FrameworkError([f"{change.path} 越出项目目录"])


def _backup(project_dir: Path) -> Path:
    """把现有 .spindle/ 整体复制到 runtime/backups/<时间戳>/。

    备份目录本身就在 .spindle/ 里，复制时必须跳过 runtime/，否则会自我递归。
    """
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup_dir = project_dir / SPINDLE_DIR / BACKUP_ROOT / stamp
    backup_dir.parent.mkdir(parents=True, exist_ok=True)

    spindle_dir = project_dir / SPINDLE_DIR
    shutil.copytree(spindle_dir, backup_dir, dirs_exist_ok=True, ignore=_skip_runtime(spindle_dir))
    return backup_dir


def _atomic_write(target: Path, content: str) -> None:
    """同目录临时文件 + os.replace；跨盘或中断都不会留下半个文件。"""
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=".tmp-", suffix=target.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(tmp_name, target)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def load_after_apply(project_dir: Path):
    """应用后重新加载框架，调用方拿到的是校验通过的快照。"""
    return load_framework(project_dir)
