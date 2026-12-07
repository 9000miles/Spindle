"""工具循环与 bootstrap 运行测试：用假模型替代真实调用。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.models.client import ChatReply, ModelCallError
from app.models.config import ResolvedModel
from app.runtime import bootstrap as boot
from app.runtime import loop

MODEL = ResolvedModel(
    provider="nvidia", base_url="https://x/v1", api_key="k", model="m", source="global"
)


def _reply(text: str = "", calls: list[dict[str, Any]] | None = None) -> ChatReply:
    return ChatReply(
        text=text,
        tool_calls=tuple(
            {"id": c["id"], "name": c["name"], "arguments": c["arguments"]} for c in (calls or [])
        ),
    )


class ScriptedChat:
    """按顺序返回预设回复，并记录每次收到的消息。"""

    def __init__(self, replies: list[ChatReply | Exception]) -> None:
        self.replies = list(replies)
        self.calls: list[list[dict[str, Any]]] = []

    def __call__(self, model, messages, *, tools=None, temperature=0.2):  # noqa: ANN001
        self.calls.append(list(messages))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def test_loop_returns_when_no_tool_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = ScriptedChat([_reply("搞定")])
    monkeypatch.setattr(loop, "chat", fake)
    result = loop.run(MODEL, [{"role": "user", "content": "hi"}], tools=[], handlers={})
    assert result.final_text == "搞定"
    assert any(e["kind"] == "run.finished" for e in result.events)


def test_loop_executes_tool_and_feeds_result_back(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = ScriptedChat(
        [
            _reply(calls=[{"id": "c1", "name": "echo", "arguments": '{"x": 1}'}]),
            _reply("收到"),
        ]
    )
    monkeypatch.setattr(loop, "chat", fake)
    seen: list[dict[str, Any]] = []

    def echo(args: dict[str, Any]) -> dict[str, Any]:
        seen.append(args)
        return {"ok": args["x"]}

    result = loop.run(MODEL, [{"role": "user", "content": "hi"}], tools=[], handlers={"echo": echo})
    assert seen == [{"x": 1}]
    assert result.final_text == "收到"
    tool_message = fake.calls[1][-1]
    assert tool_message["role"] == "tool"
    assert '"ok": 1' in tool_message["content"]


def test_loop_reports_unknown_tool_to_model(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = ScriptedChat(
        [_reply(calls=[{"id": "c1", "name": "nope", "arguments": "{}"}]), _reply("好的")]
    )
    monkeypatch.setattr(loop, "chat", fake)
    result = loop.run(MODEL, [{"role": "user", "content": "hi"}], tools=[], handlers={})
    assert "未知工具" in fake.calls[1][-1]["content"]
    assert result.final_text == "好的"


def test_tool_exception_becomes_result(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = ScriptedChat(
        [_reply(calls=[{"id": "c1", "name": "boom", "arguments": "{}"}]), _reply("明白了")]
    )
    monkeypatch.setattr(loop, "chat", fake)

    def boom(args: dict[str, Any]) -> None:
        raise RuntimeError("炸了")

    loop.run(MODEL, [{"role": "user", "content": "hi"}], tools=[], handlers={"boom": boom})
    assert "炸了" in fake.calls[1][-1]["content"]


def test_bad_arguments_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = ScriptedChat(
        [_reply(calls=[{"id": "c1", "name": "echo", "arguments": "not json"}]), _reply("ok")]
    )
    monkeypatch.setattr(loop, "chat", fake)
    loop.run(MODEL, [{"role": "user", "content": "hi"}], tools=[], handlers={"echo": lambda a: a})
    assert "JSON 对象" in fake.calls[1][-1]["content"]


def test_loop_gives_up_after_max_steps(monkeypatch: pytest.MonkeyPatch) -> None:
    """模型一直要工具时不能无限跑，必须明确失败。"""
    fake = ScriptedChat(
        [_reply(calls=[{"id": f"c{i}", "name": "echo", "arguments": "{}"}]) for i in range(3)]
    )
    monkeypatch.setattr(loop, "chat", fake)
    with pytest.raises(ModelCallError, match="3 步"):
        loop.run(
            MODEL,
            [{"role": "user", "content": "hi"}],
            tools=[],
            handlers={"echo": lambda a: {}},
            max_steps=3,
        )


def test_loop_stop_when_ends_early(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = ScriptedChat([_reply(calls=[{"id": "c1", "name": "done", "arguments": "{}"}])])
    monkeypatch.setattr(loop, "chat", fake)
    result = loop.run(
        MODEL,
        [{"role": "user", "content": "hi"}],
        tools=[],
        handlers={"done": lambda a: {"ok": True}},
        stop_when=lambda state: True,
    )
    assert any(e["kind"] == "run.stopped" for e in result.events)


def test_scan_skips_noise_dirs(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print(1)", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "x.js").write_text("x", encoding="utf-8")
    (tmp_path / "README.md").write_text("# 项目", encoding="utf-8")

    result = boot._scan(tmp_path, {})
    joined = "\n".join(result["tree"])
    assert "src/main.py" in joined
    assert "node_modules" not in joined
    assert result["files"]["README.md"] == "# 项目"


def test_scan_truncates_huge_trees(tmp_path: Path) -> None:
    for i in range(boot.SCAN_LIMIT + 20):
        (tmp_path / f"f{i}.txt").write_text("x", encoding="utf-8")
    result = boot._scan(tmp_path, {})
    assert result["truncated"] is True
    assert result["tree"][-1] == "...(已截断)"


def test_bootstrap_stops_after_proposal(monkeypatch: pytest.MonkeyPatch) -> None:
    """提案提交后立刻收工，不让模型继续跑。"""
    created: list[tuple] = []

    def propose(type_: str, files: list, reason: str) -> str:
        created.append((type_, files, reason))
        return "prop_1"

    fake = ScriptedChat(
        [
            _reply(calls=[{"id": "c1", "name": "scan_project", "arguments": "{}"}]),
            _reply(
                calls=[
                    {
                        "id": "c2",
                        "name": "propose_change",
                        "arguments": (
                            '{"type":"framework_create","reason":"需要一个执行者",'
                            '"files":[{"path":".spindle/project.yaml","content":"x"}]}'
                        ),
                    }
                ]
            ),
        ]
    )
    monkeypatch.setattr(loop, "chat", fake)

    result = boot.run_bootstrap(MODEL, Path("."), project_name="Demo", propose=propose)
    assert result.proposal_id == "prop_1"
    assert created[0][0] == "framework_create"
    assert created[0][2] == "需要一个执行者"


def test_bootstrap_rejects_empty_files(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = ScriptedChat(
        [
            _reply(
                calls=[
                    {
                        "id": "c1",
                        "name": "propose_change",
                        "arguments": '{"type":"framework_create","reason":"r","files":[]}',
                    }
                ]
            ),
            _reply("我改一下"),
        ]
    )
    monkeypatch.setattr(loop, "chat", fake)
    result = boot.run_bootstrap(MODEL, Path("."), project_name="D", propose=lambda *a: "x")
    assert result.proposal_id is None
    assert "files 必须是非空数组" in fake.calls[1][-1]["content"]


def test_bootstrap_rejects_missing_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = ScriptedChat(
        [
            _reply(
                calls=[
                    {
                        "id": "c1",
                        "name": "propose_change",
                        "arguments": (
                            '{"type":"framework_create","reason":"",'
                            '"files":[{"path":".spindle/project.yaml","content":"x"}]}'
                        ),
                    }
                ]
            ),
            _reply("好"),
        ]
    )
    monkeypatch.setattr(loop, "chat", fake)
    boot.run_bootstrap(MODEL, Path("."), project_name="D", propose=lambda *a: "x")
    assert "提案理由" in fake.calls[1][-1]["content"]


def test_schema_lists_required_rules() -> None:
    schema = boot._schema()
    assert ".spindle/organization.yaml" in schema["files"]
    assert any("只有一个根角色" in rule for rule in schema["rules"])
