"""运行时测试：用脚本化假模型驱动真实 deepagents 图，不联网。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import HumanMessage

from app.models.config import ResolvedModel
from app.runtime import agent
from app.runtime import commander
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
        messages=[HumanMessage(content="开始")],
        **kwargs,
    )


def test_run_returns_final_text(tmp_path: Path) -> None:
    result = _run(tmp_path, [say("搞定")])
    assert result.final_text == "搞定"
    kinds = [e["kind"] for e in result.events]
    assert "run.started" in kinds
    assert "message.delta" in kinds
    assert kinds[-1] == "run.finished"


def test_run_accepts_history(tmp_path: Path) -> None:
    """多轮对话要把历史一起喂给模型，否则总指挥会失忆。"""
    from langchain_core.messages import AIMessage

    result = agent.run(
        ScriptedChat(replies=[say("记得")]),
        project_dir=_project(tmp_path),
        system_prompt="你是测试角色",
        messages=[
            HumanMessage(content="我叫小明"),
            AIMessage(content="记住了"),
            HumanMessage(content="我叫什么"),
        ],
    )
    assert result.final_text == "记得"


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
    """只读角色即便将来放开了写工具，permissions 这一层也要拦住。"""
    permissions = agent.write_permissions(())
    assert permissions[-1].mode == "deny"
    assert permissions[-1].paths == ["/**"]
    assert "write" in permissions[-1].operations


def test_write_paths_become_allow_rules() -> None:
    """执行角色的写边界翻译成 allow 规则，且必须在兜底 deny 之前。"""
    permissions = agent.write_permissions(["docs/**", "src"])
    assert [rule.mode for rule in permissions] == ["allow", "allow", "deny"]
    assert permissions[0].paths == ["/docs/**"]
    assert permissions[1].paths == ["/src"]


def test_directory_write_path_covers_children(tmp_path: Path) -> None:
    """role.yaml 常见的 `docs/` 目录边界必须覆盖子文件，不能第一条就落到 deny。"""
    permissions = agent.write_permissions(["docs/"])
    assert permissions[0].paths == ["/docs{,/**}"]


def test_write_paths_drop_escapes() -> None:
    """绝对路径与 `..` 一律丢弃，边界不能靠角色定义自己守住。"""
    permissions = agent.write_permissions(["/etc/passwd", "../outside", ""])
    assert [rule.mode for rule in permissions] == ["deny"]


def test_executor_writes_inside_boundary(tmp_path: Path) -> None:
    """执行角色能真的写到写边界内——M0 的 deny 在这里按 boundaries.write 放开。"""
    project = _project(tmp_path)
    (project / "docs").mkdir()
    result = agent.run(
        ScriptedChat(
            replies=[
                tool_call("c1", "write_file", file_path="/docs/a.md", content="内容"),
                say("写好了"),
            ]
        ),
        project_dir=project,
        system_prompt="你是执行角色",
        messages=[HumanMessage(content="写文件")],
        write_paths=["docs/**"],
    )
    assert result.final_text == "写好了"
    assert (project / "docs" / "a.md").read_text(encoding="utf-8") == "内容"


def test_executor_directory_boundary_writes_child(tmp_path: Path) -> None:
    """`docs/` 目录边界要能让执行角色真的写入 docs/README.md。"""
    project = _project(tmp_path)
    (project / "docs").mkdir()
    result = agent.run(
        ScriptedChat(
            replies=[
                tool_call("c1", "write_file", file_path="/docs/README.md", content="真内容"),
                say("写好了"),
            ]
        ),
        project_dir=project,
        system_prompt="你是执行角色",
        messages=[HumanMessage(content="写文件")],
        write_paths=["docs/"],
    )
    assert (project / "docs" / "README.md").read_text(encoding="utf-8") == "真内容"


def test_executor_cannot_write_outside_boundary(tmp_path: Path) -> None:
    """边界之外必须被拒：这是角色权限的唯一实际拦截点。"""
    project = _project(tmp_path)
    result = agent.run(
        ScriptedChat(
            replies=[
                tool_call("c1", "write_file", file_path="/src/main.py", content="坏"),
                say("好"),
            ]
        ),
        project_dir=project,
        system_prompt="你是执行角色",
        messages=[HumanMessage(content="写文件")],
        write_paths=["docs/**"],
    )
    assert result.final_text == "好"
    assert (project / "src" / "main.py").read_text(encoding="utf-8") == "print(1)\n"
    results = [e for e in result.events if e["kind"] == "tool.result"]
    assert "permission" in results[0]["result"].lower()


def test_run_gives_up_after_max_steps(tmp_path: Path) -> None:
    """模型一直要工具时不能无限跑，必须明确失败。"""
    replies = [tool_call(f"c{i}", "ls", path="/") for i in range(6)]
    with pytest.raises(Exception):
        _run(tmp_path, replies, max_steps=2)


def test_event_sink_receives_events(tmp_path: Path) -> None:
    seen: list[dict[str, Any]] = []
    _run(tmp_path, [say("好")], on_event=seen.append)
    assert any(e["kind"] == "run.finished" for e in seen)


def test_commander_records_proposal(tmp_path: Path) -> None:
    """总指挥的提案工具要把提案 id 带回结果，对话页据此显示链接。"""
    created: list[tuple] = []

    def propose(type_: str, files: list, reason: str) -> str:
        created.append((type_, files, reason))
        return "prop_1"

    result = commander.run_turn(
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
        project_dir=_project(tmp_path),
        messages=[HumanMessage(content="设计组织")],
        propose=propose,
    )
    assert result.proposal_id == "prop_1"
    assert result.final_text == "设计好了"
    assert created[0][0] == "framework_create"
    assert created[0][2] == "需要一个执行者"


def test_commander_records_all_proposals_in_one_turn(tmp_path: Path) -> None:
    """一轮提交多份提案时每份 id 都要记录，聊天才能逐个给入口（Issue #10）。"""
    counter = {"n": 0}

    def propose(type_: str, files: list, reason: str) -> str:
        counter["n"] += 1
        return f"prop_{counter['n']}"

    file_arg = [{"path": ".spindle/project.yaml", "content": "x"}]
    result = commander.run_turn(
        ScriptedChat(
            replies=[
                tool_call("c1", "propose_change", type="framework_create", reason="r1", files=file_arg),
                tool_call("c2", "propose_change", type="framework_update", reason="r2", files=file_arg),
                say("都提好了"),
            ]
        ),
        project_dir=_project(tmp_path),
        messages=[HumanMessage(content="设计组织")],
        propose=propose,
    )
    assert result.proposal_ids == ["prop_1", "prop_2"]
    assert result.proposal_id == "prop_1"  # 旧字段兼容：仍指向第一份


def test_commander_rejects_empty_files(tmp_path: Path) -> None:
    result = commander.run_turn(
        ScriptedChat(
            replies=[
                tool_call("c1", "propose_change", type="framework_create", reason="r", files=[]),
                say("我改一下"),
            ]
        ),
        project_dir=_project(tmp_path),
        messages=[HumanMessage(content="设计组织")],
        propose=lambda *a: "x",
    )
    assert result.proposal_id is None
    results = [e for e in result.events if e["kind"] == "tool.result"]
    assert "files 必须是非空数组" in results[0]["result"]


def test_commander_rejects_missing_reason(tmp_path: Path) -> None:
    result = commander.run_turn(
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
        project_dir=_project(tmp_path),
        messages=[HumanMessage(content="设计组织")],
        propose=lambda *a: "x",
    )
    assert result.proposal_id is None
    results = [e for e in result.events if e["kind"] == "tool.result"]
    assert "提案理由" in results[0]["result"]


def test_system_prompt_reports_framework_status(tmp_path: Path) -> None:
    """框架状态要写进提示词，省掉一次工具往返。"""
    prompt = commander.build_system_prompt(_project(tmp_path))
    assert "missing" in prompt
    assert "read_framework_schema" in prompt


def test_system_prompt_requires_complete_framework_create(tmp_path: Path) -> None:
    """框架缺失时提示词要求一次性提交完整框架，不拆碎片（Issue #7）。"""
    prompt = commander.build_system_prompt(_project(tmp_path))
    assert "一次性提交一份完整的 framework_create" in prompt
    assert "不要拆成" in prompt


def test_system_prompt_requires_business_write_boundary(tmp_path: Path) -> None:
    """框架提示词必须要求角色声明业务写路径，否则执行角色无法落盘（Issue #13）。"""
    prompt = commander.build_system_prompt(_project(tmp_path))
    assert "业务路径" in prompt
    assert "无法落盘" in prompt


def test_propose_change_returns_validation_error(tmp_path: Path) -> None:
    """提案校验失败时把错误回给模型，让它补齐文件再提（Issue #7）。"""
    from app.bootstrap.schema import FrameworkError

    def bad_propose(type_: str, files: list, reason: str) -> str:
        raise FrameworkError(["缺少 organization.yaml"])

    result = commander.run_turn(
        ScriptedChat(
            replies=[
                tool_call(
                    "c1",
                    "propose_change",
                    type="framework_create",
                    reason="r",
                    files=[{"path": ".spindle/project.yaml", "content": "x"}],
                ),
                say("我补齐再提"),
            ]
        ),
        project_dir=_project(tmp_path),
        messages=[HumanMessage(content="设计组织")],
        propose=bad_propose,
    )
    assert result.proposal_id is None
    results = [e for e in result.events if e["kind"] == "tool.result"]
    assert "提案校验未通过" in results[0]["result"]
    assert "缺少 organization.yaml" in results[0]["result"]


def test_schema_lists_required_rules() -> None:
    schema = commander._schema()
    assert ".spindle/organization.yaml" in schema["files"]
    assert any("只有一个根角色" in rule for rule in schema["rules"])
    assert any("业务路径" in rule for rule in schema["rules"])


def test_executor_prompt_has_landing_guidance(tmp_path: Path) -> None:
    """执行角色提示词要讲清往哪落盘，避免模型反复探索错路径（Issue #13）。"""
    from app.runtime.executor import build_prompt
    from app.bootstrap.schema import Framework, Role

    framework = Framework(
        project={"name": "演示"},
        root="writer",
        roles=(
            Role(
                id="writer",
                title="文档工程师",
                reports_to=None,
                definition={"id": "writer", "mission": "写文档", "boundaries": {"write": ["docs/"]}},
            ),
        ),
    )
    (tmp_path / "docs").mkdir()
    prompt = build_prompt(
        framework=framework,
        task=type("T", (), {"id": "t1", "title": "创建 hello.txt", "acceptance_criteria": "内容 hello"})(),
        role_id="writer",
        title="文档工程师",
        write_paths=["docs/"],
        project_dir=tmp_path,
    )
    assert "write_file" in prompt
    assert "项目根用 / 表示" in prompt


def test_role_dialog_uses_role_identity(tmp_path: Path) -> None:
    """角色对话提示词必须是角色自己的身份，不能退化成总指挥口吻。"""
    from app.runtime.executor import build_dialog_prompt
    from test_bootstrap import (  # type: ignore[import-not-found]
        COMMANDER_ROLE,
        ORGANIZATION_YAML,
        PROJECT_YAML,
        WRITER_ROLE,
    )

    spindle = tmp_path / ".spindle"
    (spindle / "roles" / "commander").mkdir(parents=True)
    (spindle / "roles" / "writer").mkdir(parents=True)
    (spindle / "project.yaml").write_text(PROJECT_YAML, encoding="utf-8")
    (spindle / "organization.yaml").write_text(ORGANIZATION_YAML, encoding="utf-8")
    (spindle / "roles" / "commander" / "role.yaml").write_text(COMMANDER_ROLE, encoding="utf-8")
    (spindle / "roles" / "writer" / "role.yaml").write_text(WRITER_ROLE, encoding="utf-8")

    prompt = build_dialog_prompt(project_dir=tmp_path, role_id="writer")
    assert "文档工程师" in prompt
    assert "writer" in prompt
    assert "不是总指挥" in prompt
    assert "按任务" in prompt or "文档" in prompt  # mission 来自角色定义

    from app.bootstrap.schema import FrameworkError

    with pytest.raises(FrameworkError):
        build_dialog_prompt(project_dir=tmp_path, role_id="不存在")


def test_dialog_prompt_includes_commander_directive(tmp_path: Path) -> None:
    """角色对话提示词必须带上总指挥本轮指示，且明确不让角色复述它。"""
    from app.runtime.executor import build_dialog_prompt
    from test_bootstrap import (  # type: ignore[import-not-found]
        COMMANDER_ROLE,
        ORGANIZATION_YAML,
        PROJECT_YAML,
        WRITER_ROLE,
    )

    spindle = tmp_path / ".spindle"
    (spindle / "roles" / "commander").mkdir(parents=True)
    (spindle / "roles" / "writer").mkdir(parents=True)
    (spindle / "project.yaml").write_text(PROJECT_YAML, encoding="utf-8")
    (spindle / "organization.yaml").write_text(ORGANIZATION_YAML, encoding="utf-8")
    (spindle / "roles" / "commander" / "role.yaml").write_text(COMMANDER_ROLE, encoding="utf-8")
    (spindle / "roles" / "writer" / "role.yaml").write_text(WRITER_ROLE, encoding="utf-8")

    prompt = build_dialog_prompt(
        project_dir=tmp_path, role_id="writer", directive="只回答文档结构，别谈代码"
    )
    assert "总指挥本轮指示" in prompt
    assert "只回答文档结构，别谈代码" in prompt
    assert "不要复述指示" in prompt


def test_orchestrate_role_turn_captures_notice_and_directive(tmp_path: Path) -> None:
    """每轮编排从两行标记文本解析同步提示与指示；格式不符时用正文兜底。"""
    from app.runtime.commander import orchestrate_role_turn

    decision = orchestrate_role_turn(
        ScriptedChat(
            replies=[
                say("同步：这轮交给文档工程师处理结构问题。\n指示：回答时列出三个要点。")
            ]
        ),
        project_dir=tmp_path,  # 无框架：标题退回 role_id，不影响编排
        role_id="writer",
        messages=[HumanMessage(content="文档怎么组织？")],
    )
    assert decision.role_id == "writer"
    assert decision.sync_notice == "这轮交给文档工程师处理结构问题。"
    assert decision.directive == "回答时列出三个要点。"

    fallback = orchestrate_role_turn(
        ScriptedChat(replies=[say("让 writer 回答")]),
        project_dir=tmp_path,
        role_id="writer",
        messages=[HumanMessage(content="文档怎么组织？")],
    )
    assert fallback.sync_notice  # 没按格式也有同步提示
    assert fallback.directive == "让 writer 回答"


def test_orchestrate_group_turn_splits_directives_per_role(tmp_path: Path) -> None:
    """群聊编排解析主持消息与每个角色的指示；缺项用兜底不静默丢。"""
    from app.runtime.commander import orchestrate_group_turn

    decision = orchestrate_group_turn(
        ScriptedChat(
            replies=[
                say(
                    "主持：这轮让开发和质检从各自角度回答。\n"
                    "指示：dev：说明实现思路；qa：说明怎么验收"
                )
            ]
        ),
        project_dir=tmp_path,  # 无框架：标题退回 role_id
        role_ids=["dev", "qa"],
        messages=[HumanMessage(content="这个需求怎么处理？")],
    )
    assert decision.host_notice == "这轮让开发和质检从各自角度回答。"
    assert decision.directives["dev"] == "说明实现思路"
    assert decision.directives["qa"] == "说明怎么验收"

    fallback = orchestrate_group_turn(
        ScriptedChat(replies=[say("一起回答")]),
        project_dir=tmp_path,
        role_ids=["dev", "qa"],
        messages=[HumanMessage(content="这个需求怎么处理？")],
    )
    assert fallback.host_notice
    assert fallback.directives["dev"] == "一起回答"
    assert fallback.directives["qa"] == "一起回答"
