"""权限门卫：把「角色能碰什么」的确定性判断收成一个领域核心入口。

设计依据见 `Docs/设计/M3产品规划/07-权限审批与安全.md` §5「写前五层拦截」与
`06-扩展与可观测集成.md` §5「分层配置 + 诊断」。门卫只做纯逻辑判定，不依赖
Web / Agent 框架，也不调用模型——权限由宿主强制，不由模型自觉遵守。

本阶段收拢的是五层拦截里与「路径 / 工具」相关的确定性层：
角色能力（工具白名单）→ 路径写边界 → 元数据目录禁写 → 领域红线（框架文件 / DB）。
锁集合二次校验属调度层，仍由写路径锁负责，门卫不碰锁。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Sequence

from app.bootstrap.schema import SPINDLE_DIR

# 工作区目录下这些路径属运行时/框架自留地，角色一律不可写（架构红线）
_PROTECTED_PREFIXES = (".git", ".spindle", "state.db", "audit.log", "projects.yaml")
# 无写边界声明时，仅这些只读工具可用；写工具一律不可用
READ_TOOLS = ("ls", "read_file", "glob", "grep")
WRITE_TOOLS = ("write_file", "edit_file")

# 角色记忆例外：.spindle/roles/<role_id>/MEMORY.md，只有本人可写
_MEMORY_PARTS = (SPINDLE_DIR, "roles")


@dataclass(frozen=True)
class Decision:
    """一次门卫判定的结果；reason 说明命中哪一层，便于诊断与审计。"""

    allowed: bool
    reason: str


def _parts(path: str) -> tuple[str, ...]:
    """统一成 POSIX 风格分段；Windows 大小写不敏感，比较时全部小写。"""
    return tuple(p.lower() for p in PurePosixPath(path.replace("\\", "/")).parts if p != ".")


def is_own_memory(role_id: str, path: str) -> bool:
    """判断是否是角色自己的 MEMORY.md——元数据目录唯一的写例外。"""
    parts = _parts(path)
    return (
        len(parts) == 4
        and parts[:2] == _MEMORY_PARTS
        and parts[2] == role_id.lower()
        and parts[3] == "memory.md"
    )


def _boundary_parts(role_id: str, boundaries: Sequence[str]) -> list[tuple[str, ...]]:
    """过滤越界边界：只认项目内相对路径，且元数据目录仅留自身记忆。"""
    result: list[tuple[str, ...]] = []
    for raw in boundaries:
        cleaned = raw.replace("\\", "/").strip().strip("/")
        if not cleaned or cleaned.startswith("/") or ".." in cleaned.split("/"):
            continue
        if len(cleaned) > 1 and cleaned[1] == ":":  # 盘符绝对路径
            continue
        parts = _parts(cleaned)
        if parts and parts[0] == SPINDLE_DIR and not _is_memory_boundary(role_id, parts):
            continue
        result.append(parts)
    return result


def _is_memory_boundary(role_id: str, parts: tuple[str, ...]) -> bool:
    """写边界声明成 .spindle/roles/<role>/MEMORY.md 才算合法的记忆边界。"""
    return len(parts) == 4 and parts[:2] == _MEMORY_PARTS and parts[3] == "memory.md"


def _matches(boundary: tuple[str, ...], target: tuple[str, ...]) -> bool:
    """边界目录匹配整棵子树；`**` 通配任意层级，精确边界只匹配自身。"""
    if not boundary:
        return False
    if boundary == target:
        return True
    if boundary[-1] == "**":
        prefix = boundary[:-1]
        if target[: len(prefix)] == prefix:
            return True
    return len(target) > len(boundary) and target[: len(boundary)] == boundary


def _protected(path: str) -> bool:
    """框架文件 / DB / 审计日志等自留地不可写，bypass 档也不放开。"""
    parts = _parts(path)
    if not parts:
        return True
    return parts[0] in {item.lower() for item in _PROTECTED_PREFIXES}


def can_write_path(
    role_id: str, path: str, boundaries: Sequence[str], *, project_dir: Path | None = None
) -> Decision:
    """判断角色能否写某路径（相对项目根，或项目根下的绝对路径）。

    project_dir 给定时，绝对路径先解析成真实路径再判断；拒绝符号链接/重解析点
    逃逸出项目根，避免用链接绕过写边界。
    """
    if project_dir is not None:
        try:
            candidate = Path(path).expanduser().resolve()
            root = project_dir.resolve()
            candidate.relative_to(root)
            path = candidate.relative_to(root).as_posix()
        except (OSError, ValueError):
            return Decision(False, "路径越出项目目录，拒绝写入")
    own_memory = is_own_memory(role_id, path)
    if _protected(path) and not own_memory:
        return Decision(False, "框架文件/运行时自留地不可写")
    # 角色记忆是元数据目录唯一例外：不要求写边界显式声明也要能写
    if own_memory:
        return Decision(True, "命中自身 MEMORY.md 例外")
    for boundary in _boundary_parts(role_id, boundaries):
        if _matches(boundary, _parts(path)):
            return Decision(True, "命中角色写边界")
    return Decision(False, "未命中角色写边界")


def can_use_tool(role_id: str, tool: str, allowed_tools: Sequence[str] | None = None) -> Decision:
    """判断角色能否用某工具：denied 优先，allowed_tools 缺省时按只读默认。"""
    name = tool.strip().lower()
    if allowed_tools is None:
        allowed = set(READ_TOOLS)
    else:
        allowed = {item.strip().lower() for item in allowed_tools}
    denied = {item.strip().lower() for item in (allowed_tools or ()) if item.startswith("!")}
    if name in denied or (f"!{name}") in denied:
        return Decision(False, "工具被角色显式禁用")
    if name in WRITE_TOOLS and allowed_tools is None:
        return Decision(False, "无写边界声明，写工具不可用")
    if name in allowed:
        return Decision(True, "命中角色工具白名单")
    return Decision(False, "工具不在角色能力范围")
