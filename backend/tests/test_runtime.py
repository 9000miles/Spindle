"""运行时测试：用脚本化假模型驱动真实 deepagents 图，不联网。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.models.config import ResolvedModel
from app.runtime import agent
from app.runtime import bootstrap as boot
from fake_model import ScriptedChat, say, tool_call

MODEL = ResolvedModel(
    provider="nvidia", base_url="https://x/v1", api_key="k", model="m", source="global"
)


def _project(tmp_path: Path) -> Path:
    (tmp_path / "README.md").write_text("# 演示项目\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print(1)\n", encoding="utf-8")
    return tmp_path


def _run(tmp_path: Path, replies: list[Any], **kwargs: Any) -> agent.AgentRun:
    return agent.run(
        ScriptedChat(replies=replies),
        project_dir=_project(tmp_path),
        system_prompt="你是测试角色",
        user_message="开始",
        **kwargs,
    )


def test_run_returns_final_text(tmp_path: Path) -> None:
    result = _run(tmp_path, [say("搞定")])
    assert result.final_text == "搞定"
    kinds = [e["kind"] for e in result.events]
    assert "run.started" in kinds
    assert "message.delta" in kinds
    assert kinds[-1] == "run.finished"


def test_run_executes_read_tool_and_reports_result(tmp_path: Path) -> None:
    """只读工具能真的读到项目文件，工具调用与结果都进事件流。"""
    result = _run(
        tmp_path,
        [tool_call("c1", "read_file", file_path="/README.md"), say("看完了")],
    )
    assert result.final_text == "看完了"
    calls = [e for e in result.events if e["kind"] == "tool.call"]
    results = [e for e in result.events if e["kind"] == "tool.result"]
    assert calls[0]["name"] == "read_file"
    assert "演示项目" in results[0]["result"]


def test_write_is_denied(tmp_path: Path) -> None:
    """模型绝不能直接写磁盘：写框架文件必须走提案。"""
    result = _run(
        tmp_path,
        [tool_call("c1", "write_file", file_path="/x.txt", content="坏"), say("好")],
    )
    results = [e for e in result.events if e["kind"] == "tool.result"]
    assert "not a valid tool" in results[0]["result"]
    assert not (tmp_path / "x.txt").exists()


def test_permissions_block_writes(tmp_path: Path) -> None:
    """即便将来放开了写工具，permissions 这一层也要拦住。"""
    permissions = agent._write_permissions()
    assert permissions[0].mode == "deny"
    assert "write" in permissions[0].operations


def test_run_gives_up_after_max_steps(tmp_path: Path) -> None:
    """模型一直要工具时不能无限跑，必须明确失败。"""
    replies = [tool_call(f"c{i}", "ls", path="/") for i in range(6)]
    with pytest.raises(Exception):
        _run(tmp_path, replies, max_steps=2)


def test_event_sink_receives_events(tmp_path: Path) -> None:
    seen: list[dict[str, Any]] = []
    _run(tmp_path, [say("好")], on_event=seen.append)
    assert any(e["kind"] == "run.finished" for e in seen)


def test_bootstrap_records_proposal(tmp_path: Path) -> None:
    created: list[tuple] = []

    def propose(type_: str, files: list, reason: str) -> str:
        created.append((type_, files, reason))
        return "prop_1"

    result = boot.run_bootstrap(
        ScriptedChat(
            replies=[
                tool_call("c1", "read_framework_schema"),
                tool_call(
                    "c2",
                    "propose_change",
                    type="framework_create",
                    reason="需要一个执行者",
                    files=[{"path": ".spindle/project.yaml", "content": "x"}],
                ),
                say("设计好了"),
            ]
        ),
        _project(tmp_path),
        project_name="Demo",
        propose=propose,
    )
    assert result.proposal_id == "prop_1"
    assert result.text == "设计好了"
    assert created[0][0] == "framework_create"
    assert created[0][2] == "需要一个执行者"


def test_bootstrap_rejects_empty_files(tmp_path: Path) -> None:
    result = boot.run_bootstrap(
        ScriptedChat(
            replies=[
                tool_call(
                    "c1", "propose_change", type="framework_create", reason="r", files=[]
                ),
                say("我改一下"),
            ]
        ),
        _project(tmp_path),
        project_name="D",
        propose=lambda *a: "x",
    )
    assert result.proposal_id is None
    results = [e for e in result.events if e["kind"] == "tool.result"]
    assert "files 必须是非空数组" in results[0]["result"]


def test_bootstrap_rejects_missing_reason(tmp_path: Path) -> None:
    result = boot.run_bootstrap(
        ScriptedChat(
            replies=[
                tool_call(
                    "c1",
                    "propose_change",
                    type="framework_create",
                    reason="  ",
                    files=[{"path": ".spindle/project.yaml", "content": "x"}],
                ),
                say("好"),
            ]
        ),
        _project(tmp_path),
        project_name="D",
        propose=lambda *a: "x",
    )
    assert result.proposal_id is None
    results = [e for e in result.events if e["kind"] == "tool.result"]
    assert "提案理由" in results[0]["result"]


def test_schema_lists_required_rules() -> None:
    schema = boot._schema()
    assert ".spindle/organization.yaml" in schema["files"]
    assert any("只有一个根角色" in rule for rule in schema["rules"])
