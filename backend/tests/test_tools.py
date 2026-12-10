"""工具登记处测试：登记可查、字段完整、现有工具都在、过滤生效。

这里只读 runtime 模块里工具的名字，不改也不执行任何工具逻辑。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.domain import tools


def test_builtin_tools_registered_on_import() -> None:
    """模块一加载，内置工具就应全部登记好。"""
    assert tools.get_tool("read_file") is not None
    assert len(tools.list_tools()) == 16


def test_get_tool_returns_complete_fields() -> None:
    """按名取到的是完整 ToolSpec，六个字段一个不少。"""
    spec = tools.get_tool("submit_result")
    assert spec is not None
    assert spec.name == "submit_result"
    assert spec.description
    assert spec.input_schema["type"] == "object"
    assert "summary" in spec.input_schema["properties"]
    assert spec.risk_tier in tools.ALLOWED_RISK_TIERS
    assert spec.capability == "spindle.submit_report"


def test_path_scope_records_write_boundary() -> None:
    """写工具的边界用哨兵表达「引用角色写边界」，读工具限定项目根。"""
    write = tools.get_tool("write_file")
    read = tools.get_tool("read_file")
    assert write is not None and write.path_scope is not None
    assert tools.ROLE_BOUNDARY in write.path_scope.patterns
    assert read is not None and read.path_scope is not None
    assert read.path_scope.patterns == ("/**",)


def test_register_rejects_duplicate_name() -> None:
    """同名重复登记要报错，不能静默覆盖工具元数据。"""
    spec = tools.get_tool("read_file")
    assert spec is not None
    with pytest.raises(ValueError):
        tools.register(spec)


def test_list_filter_by_capability() -> None:
    """按 capability（标签）过滤，只返回同类工具。"""
    read = tools.list_tools(capability="filesystem.read")
    assert [spec.name for spec in read] == ["read_file"]
    writes = {spec.name for spec in tools.list_tools(capability="filesystem.write")}
    assert writes == {"write_file", "edit_file"}


def test_list_filter_by_risk_tier() -> None:
    """按风险档过滤，非该档的工具不出现。"""
    privileged = tools.list_tools(risk_tier="privileged")
    assert [spec.name for spec in privileged] == ["propose_change"]
    assert all(
        spec.risk_tier == "read" for spec in tools.list_tools(risk_tier="read")
    )


def test_all_framework_file_tools_registered() -> None:
    """agent.py 里配给框架的文件工具，每一个都要能查到登记。"""
    from app.runtime.agent import READ_TOOLS, WRITE_TOOLS

    for name in set(READ_TOOLS) | set(WRITE_TOOLS):
        assert tools.get_tool(name) is not None, f"未登记的文件工具：{name}"


def test_all_commander_tools_registered() -> None:
    """总指挥实际挂出的工具，每一个都要能查到登记。"""
    from app.runtime import commander

    built = commander.build_tools(lambda *a, **k: "p", None)
    for tool in built:
        assert tools.get_tool(tool.name) is not None, f"未登记的总指挥工具：{tool.name}"


def test_all_executor_and_review_tools_registered() -> None:
    """执行角色的提交/派活/任务工具与检查角色的提交工具都要登记。"""
    from app.runtime import executor, review

    framework = SimpleNamespace(
        descendants=lambda _role: set(), roles=[]
    )
    names = [
        executor.make_submit_tool().name,
        review.SUBMIT_REVIEW_TOOL,
        *(tool.name for tool in executor._team_tools(None, "r", "t", framework)),
        *(tool.name for tool in executor._dialog_tools(None, "r")),
    ]
    for name in names:
        assert tools.get_tool(name) is not None, f"未登记的工具：{name}"
