"""`docs/**` 这类写边界字符串 → 权限规则模式，纯领域逻辑。

deepagents 的规则是「首条命中即生效，全不命中则放行」，所以必须最后用 deny `/**`
兜底；顺序反了会把所有写入都拒掉。这里与 `permissions.can_write_path` 共用
同一套边界净化口径，避免运行时与门卫对同一条边界给出不同结论。
"""

from __future__ import annotations

from typing import Sequence

from deepagents.middleware.filesystem import FilesystemPermission


def _virtual_pattern(raw: str) -> str | None:
    """把相对写边界转成虚拟路径模式；越界或绝对路径一律丢弃。"""
    cleaned = raw.replace("\\", "/").strip()
    if not cleaned or cleaned.startswith("/") or ".." in cleaned.split("/"):
        return None
    if len(cleaned) > 1 and cleaned[1] == ":":  # 盘符绝对路径
        return None
    # 目录型边界（docs/）只匹配目录本身，加 /** 才能覆盖整棵子树
    directory = cleaned.endswith("/")
    pattern = f"/{cleaned.strip('/')}"
    return f"{pattern}{{,/**}}" if directory else pattern


def write_permissions(write_paths: Sequence[str]) -> list[FilesystemPermission]:
    """角色写边界翻译成 allow 规则 + 末尾兜底 deny。"""
    rules: list[FilesystemPermission] = []
    for raw in write_paths:
        pattern = _virtual_pattern(raw)
        if pattern is not None:
            rules.append(
                FilesystemPermission(operations=["write"], paths=[pattern], mode="allow")
            )
    rules.append(FilesystemPermission(operations=["write"], paths=["/**"], mode="deny"))
    return rules
