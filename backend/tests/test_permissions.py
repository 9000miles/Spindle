"""权限门卫测试：路径写边界、元数据禁写、工具白名单与越界逃逸。"""

from __future__ import annotations

from pathlib import Path

from app.domain.permissions import can_use_tool, can_write_path, is_own_memory

ROLE = "coder"


def test_write_inside_boundary_allowed() -> None:
    """命中角色写边界 → 允许，并说明命中哪一层。"""
    decision = can_write_path(ROLE, "src/app.py", ["src/**"])
    assert decision.allowed
    assert "写边界" in decision.reason


def test_write_outside_boundary_denied() -> None:
    """写边界之外的路径 → 明确拒绝。"""
    decision = can_write_path(ROLE, "docs/readme.md", ["src/**"])
    assert not decision.allowed
    assert "写边界" in decision.reason


def test_framework_metadata_denied_except_own_memory() -> None:
    """.spindle 下的框架文件禁写；只有本人 MEMORY.md 例外。"""
    assert not can_write_path(ROLE, ".spindle/organization.yaml", ["src/**"]).allowed
    assert not can_write_path(ROLE, ".spindle/roles/boss/MEMORY.md", ["src/**"]).allowed
    own = can_write_path(ROLE, ".spindle/roles/coder/MEMORY.md", ["src/**"])
    assert own.allowed and is_own_memory(ROLE, ".spindle/roles/coder/MEMORY.md")


def test_absolute_path_outside_project_denied(tmp_path: Path) -> None:
    """绝对路径越出项目根 → 拒绝，不能靠字符串边界绕过。"""
    project = tmp_path / "project"
    project.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    decision = can_write_path(ROLE, str(outside), ["**"], project_dir=project)
    assert not decision.allowed
    assert "越出项目" in decision.reason


def test_tool_allow_and_deny() -> None:
    """工具在白名单 → 允许；显式 !deny 或被排除 → 拒绝。"""
    assert can_use_tool(ROLE, "read_file").allowed
    assert not can_use_tool(ROLE, "write_file").allowed
    assert can_use_tool(ROLE, "write_file", ["write_file", "read_file"]).allowed
    assert not can_use_tool(ROLE, "bash", ["read_file", "!bash"]).allowed


def test_boundary_with_backslash_and_case_insensitive() -> None:
    """Windows 反斜杠与大小写差异不能改变判定。"""
    assert can_write_path(ROLE, "docs\\Guide.md", ["DOCS/**"]).allowed
