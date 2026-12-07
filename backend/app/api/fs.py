"""目录浏览：给「打开目录」浮层用，一个入口覆盖新建 / 载入 / 接入。

只读、只列目录，不返回文件内容；跨站与远程访问由全局中间件挡住。
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.bootstrap.schema import SPINDLE_DIR, check_framework

router = APIRouter(prefix="/api/fs", tags=["fs"])

# 目录列表只列一层，避免大目录把响应撑爆
MAX_ENTRIES = 500


class DirEntry(BaseModel):
    name: str
    path: str
    has_framework: bool
    role_count: int
    empty: bool
    entries: int
    registered: bool


@router.get("/directories")
def list_directories(
    path: str = Query(default="", description="要浏览的目录；留空返回驱动器或家目录"),
    registered_paths: str = Query(default="", description="已登记的项目路径，逗号分隔"),
) -> dict:
    """列出子目录；每项带「是否含 .spindle / 是否空目录」，供前端标标签。"""
    base = Path(path).expanduser() if path else Path.home()
    base = base.resolve()
    if not base.is_dir():
        return {"path": str(base), "parent": _parent(base), "entries": [], "error": "目录不存在"}

    known = {p.strip().lower() for p in registered_paths.split(",") if p.strip()}
    entries: list[DirEntry] = []
    try:
        children = sorted(
            (c for c in base.iterdir() if _is_visible_dir(c)), key=lambda c: c.name.lower()
        )
    except OSError as exc:
        return {"path": str(base), "parent": _parent(base), "entries": [], "error": str(exc)}

    for child in children[:MAX_ENTRIES]:
        entries.append(_entry(child, known))

    return {
        "path": str(base),
        "parent": _parent(base),
        "entries": [e.model_dump() for e in entries],
        "truncated": len(children) > MAX_ENTRIES,
    }


def _is_visible_dir(path: Path) -> bool:
    """跳过隐藏目录与常见的噪声目录；它们是文件不是候选项目。"""
    if path.name.startswith("."):
        return False
    if path.name in {"node_modules", "__pycache__", "venv", ".venv"}:
        return False
    try:
        return path.is_dir()
    except OSError:
        return False


def _entry(path: Path, known: set[str]) -> DirEntry:
    has_framework = (path / SPINDLE_DIR).is_dir()
    role_count = 0
    if has_framework:
        status, _ = check_framework(path)
        role_count = _count_roles(path) if status == "valid" else 0
    try:
        count = sum(1 for _ in path.iterdir())
    except OSError:
        count = 0
    return DirEntry(
        name=path.name,
        path=str(path),
        has_framework=has_framework,
        role_count=role_count,
        empty=count == 0,
        entries=count,
        registered=str(path).lower() in known,
    )


def _count_roles(project_dir: Path) -> int:
    roles_dir = project_dir / SPINDLE_DIR / "roles"
    if not roles_dir.is_dir():
        return 0
    return sum(1 for p in roles_dir.iterdir() if (p / "role.yaml").is_file())


def _parent(path: Path) -> str | None:
    """到根就返回 None，前端据此禁用「上一级」。"""
    return str(path.parent) if path.parent != path else None


__all__ = ["router"]
