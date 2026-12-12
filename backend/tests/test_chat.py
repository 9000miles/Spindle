"""对话存储与领域模型测试：会话唯一、消息追加、历史转模型消息。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.db import init_db
from app.domain.chat import (
    GROUP_SESSION_PREFIX,
    KIND_ASSISTANT,
    KIND_SYSTEM,
    KIND_USER,
    ChatError,
    group_session_type,
    normalize_content,
    normalize_session_type,
    role_session_type,
)
from app.orchestrator.chat import ChatService
from app.storage.chat import ChatStore


@pytest.fixture()
def store(tmp_path: Path) -> ChatStore:
    db = tmp_path / "state.db"
    init_db(db).close()
    return ChatStore(db)


def test_ensure_session_is_idempotent(store: ChatStore) -> None:
    """同一项目只应有一个总指挥会话，重复取不能建出第二条。"""
    first = store.ensure_session("proj")
    second = store.ensure_session("proj")
    assert first.id == second.id


def test_sessions_are_isolated_per_project(store: ChatStore) -> None:
    assert store.ensure_session("a").id != store.ensure_session("b").id


def test_role_session_is_isolated_from_commander(store: ChatStore) -> None:
    """角色对话与总指挥对话必须是两条消息流，互不串扰。"""
    commander = store.ensure_session("proj")
    role = store.ensure_session("proj", "role:dev")
    assert commander.id != role.id
    store.add_message(session_id=commander.id, kind=KIND_USER, content="给总指挥")
    store.add_message(session_id=role.id, kind=KIND_USER, content="给开发者")
    assert [m.content for m in store.messages(commander.id)] == ["给总指挥"]
    assert [m.content for m in store.messages(role.id)] == ["给开发者"]
    assert store.get_session("proj", "role:dev").id == role.id


def test_normalize_session_type_validates_role_id() -> None:
    assert normalize_session_type(None) == "commander"
    assert normalize_session_type("") == "commander"
    assert normalize_session_type("role:dev") == "role:dev"
    assert role_session_type("qa") == "role:qa"
    with pytest.raises(ChatError):
        normalize_session_type("role:")


def test_messages_are_appended_in_order(store: ChatStore) -> None:
    session = store.ensure_session("proj")
    store.add_message(session_id=session.id, kind=KIND_USER, content="第一句")
    store.add_message(session_id=session.id, kind=KIND_ASSISTANT, content="第二句")
    assert [m.content for m in store.messages(session.id)] == ["第一句", "第二句"]


def test_history_for_llm_skips_system_messages(store: ChatStore) -> None:
    """系统消息只是给人看的分隔，塞进上下文会污染模型。"""
    session = store.ensure_session("proj")
    store.add_message(session_id=session.id, kind=KIND_USER, content="问")
    store.add_message(session_id=session.id, kind=KIND_SYSTEM, content="—— 系统提示 ——")
    store.add_message(session_id=session.id, kind=KIND_ASSISTANT, content="答")
    history = store.history_for_llm(session.id)
    assert history == [
        {"role": "user", "content": "问"},
        {"role": "assistant", "content": "答"},
    ]


def test_summaries_report_latest_message_per_session(store: ChatStore) -> None:
    """对话块只取每个会话最后一条往来，空会话不出现。"""
    commander = store.ensure_session("proj")
    role = store.ensure_session("proj", "role:dev")
    store.ensure_session("proj", "role:qa")  # 空会话不该出现在对话块里
    store.add_message(session_id=commander.id, kind=KIND_USER, content="旧")
    store.add_message(session_id=commander.id, kind=KIND_ASSISTANT, content="总指挥最新")
    store.add_message(session_id=role.id, kind=KIND_USER, content="开发最新")
    summaries = store.summaries("proj")
    assert len(summaries) == 2
    by_type = {row["session_type"]: row for row in summaries}
    assert by_type["commander"]["last_content"] == "总指挥最新"
    assert by_type["role:dev"]["last_content"] == "开发最新"
    assert store.summaries("other") == []


def test_sync_notice_lands_only_in_commander_session(store: ChatStore, tmp_path: Path) -> None:
    """编排同步提示只落总指挥会话，角色会话看不到——总指挥页不显示角色正文。"""
    published: list[tuple[str, dict, str | None]] = []
    service = ChatService(
        store=store,
        home=tmp_path / "home",
        project_id="proj",
        project_dir=tmp_path,
        proposals=None,  # type: ignore[arg-type]  # 本测试不触发提案
        publish=lambda type_, run_id, payload, session_id=None: published.append(
            (type_, payload, session_id)
        ),
        on_done=lambda run_id: None,
    )
    service._sync_notice("这轮让开发处理接口问题。", "dev", "chat_1")

    commander = store.get_session("proj", "commander")
    role = store.get_session("proj", "role:dev")
    assert commander is not None
    assert role is None  # 同步提示不建角色会话
    messages = store.messages(commander.id)
    assert len(messages) == 1
    assert messages[0].kind == KIND_SYSTEM
    assert messages[0].content == "[dev] 这轮让开发处理接口问题。"
    assert messages[0].payload == {"kind": "orchestration_sync", "role_id": "dev"}
    # 同步提示带角色 run_id，但归属必须是总指挥会话——这是会话隔离的关键。
    assert published and published[0][0] == "chat.sync"
    assert published[0][2] == commander.id


def test_add_message_rejects_unknown_kind(store: ChatStore) -> None:
    session = store.ensure_session("proj")
    with pytest.raises(ChatError):
        store.add_message(session_id=session.id, kind="tool", content="x")


def test_payload_round_trips(store: ChatStore) -> None:
    session = store.ensure_session("proj")
    store.add_message(
        session_id=session.id, kind=KIND_ASSISTANT, content="好了", payload={"proposal_id": "p1"}
    )
    assert store.messages(session.id)[0].payload == {"proposal_id": "p1"}


def test_get_session_returns_none_when_absent(store: ChatStore) -> None:
    """只查不建：没发过消息的项目不该凭空多出一个会话。"""
    assert store.get_session("nothing") is None


def test_messages_are_capped_at_history_limit(store: ChatStore) -> None:
    """超长会话只取尾部，避免一次把几千条历史塞进上下文。"""
    session = store.ensure_session("proj")
    for index in range(12):
        store.add_message(session_id=session.id, kind=KIND_USER, content=f"m{index}")
    tail = store.messages(session.id, limit=5)
    assert [m.content for m in tail] == ["m7", "m8", "m9", "m10", "m11"]


def test_group_session_saves_and_reads_members(store: ChatStore) -> None:
    """群成员存首条用户消息 payload，后续轮次能取回；空群返回空列表。"""
    group = store.ensure_session("proj", group_session_type("g1"))
    assert store.group_members(group.id) == []
    store.add_message(
        session_id=group.id,
        kind=KIND_USER,
        content="一起聊聊",
        payload={"members": ["dev", "qa", "dev"]},
    )
    assert store.group_members(group.id) == ["dev", "qa", "dev"]


def test_group_session_is_isolated(store: ChatStore) -> None:
    """每个 @ 群是独立会话，互不串消息。"""
    g1 = store.ensure_session("proj", group_session_type("g1"))
    g2 = store.ensure_session("proj", group_session_type("g2"))
    assert g1.id != g2.id
    store.add_message(session_id=g1.id, kind=KIND_USER, content="群一")
    assert [m.content for m in store.messages(g1.id)] == ["群一"]
    assert store.messages(g2.id) == []


def test_normalize_session_type_accepts_group() -> None:
    assert group_session_type("g1") == f"{GROUP_SESSION_PREFIX}g1"
    assert normalize_session_type("group:g1") == "group:g1"
    with pytest.raises(ChatError):
        normalize_session_type("group:")


def test_normalize_content_rejects_blank() -> None:
    with pytest.raises(ChatError):
        normalize_content("   ")


def test_normalize_content_truncates_long_text() -> None:
    """超长内容截断时要留标记，不能静默丢字。"""
    text = normalize_content("x" * 50000)
    assert len(text) < 50000
    assert text.endswith("（内容过长已截断）")


def test_trace_merges_thinking_and_pairs_tool_results() -> None:
    """过程记录：连续思维链合并成一步，工具结果回填到对应调用上。"""
    from app.orchestrator.chat import _Trace

    trace = _Trace()
    trace.record({"kind": "thinking.delta", "content": "先看看"})
    trace.record({"kind": "thinking.delta", "content": "目录结构"})
    trace.record({"kind": "tool.call", "name": "ls", "arguments": {"path": "/"}})
    trace.record({"kind": "tool.result", "name": "ls", "result": "README.md"})
    trace.record({"kind": "message.delta", "content": "正文不进过程"})

    steps = trace.payload()["steps"]
    assert steps[0] == {"kind": "thinking", "text": "先看看目录结构"}
    assert steps[1] == {"kind": "tool", "name": "ls", "arguments": {"path": "/"}, "result": "README.md"}
    assert len(steps) == 2


def test_trace_is_empty_without_thinking_or_tools() -> None:
    """没有思考也没有工具时不要往消息上挂空结构。"""
    from app.orchestrator.chat import _Trace

    trace = _Trace()
    trace.record({"kind": "message.delta", "content": "直接回答"})
    assert trace.payload() == {}


class _TasksStub:
    """只需 exists 的假任务端口。"""

    def __init__(self, real: set[str]) -> None:
        self._real = real

    def exists(self, task_id: str) -> bool:
        return task_id in self._real


def _service_with_tasks(tasks: object | None) -> ChatService:
    return ChatService(
        store=ChatStore(Path("unused.db")),  # _check_task_ids 不碰库
        home=Path("unused"),
        project_id="proj",
        project_dir=Path("unused"),
        proposals=None,  # type: ignore[arg-type]
        publish=lambda *_a, **_k: None,
        on_done=lambda _r: None,
        tasks=tasks,
    )


def test_check_task_ids_flags_fabricated_id() -> None:
    """模型编造的 task ID 库里查不到，要改写并标记（Issue #16）。"""
    fake = "task_8f9e6c5d4a"
    service = _service_with_tasks(_TasksStub(set()))
    text, fabricated = service._check_task_ids(f"任务已建，ID：{fake}")
    assert fabricated is True
    assert "并不存在" in text
    assert fake in text  # 原文保留，排查仍看得到模型说了啥


def test_check_task_ids_keeps_real_id() -> None:
    """真实存在的任务 ID 不能误伤。"""
    real = "task_f7aef744f283"
    service = _service_with_tasks(_TasksStub({real}))
    text, fabricated = service._check_task_ids(f"任务已建，ID：{real}")
    assert fabricated is False
    assert text == f"任务已建，ID：{real}"


def test_check_task_ids_flags_when_any_fabricated() -> None:
    """真假混合时只要有一个编造就标记，但仍只警告一次。"""
    real, fake = "task_f7aef744f283", "task_8f9e6c5d4a"
    service = _service_with_tasks(_TasksStub({real}))
    text, fabricated = service._check_task_ids(f"{real} 和 {fake}")
    assert fabricated is True
    assert text.count("并不存在") == 1


def test_check_task_ids_skips_without_tasks() -> None:
    """bootstrap 阶段没有任务工具，校验直接跳过。"""
    text = "任务已建，ID：task_8f9e6c5d4a"
    service = _service_with_tasks(None)
    assert service._check_task_ids(text) == (text, False)


def test_check_task_ids_ignores_non_task_text() -> None:
    """没有 task_xxx 形状的正文原样放过。"""
    service = _service_with_tasks(_TasksStub(set()))
    text = "组织已经设计好了，请查看提案。"
    assert service._check_task_ids(text) == (text, False)
