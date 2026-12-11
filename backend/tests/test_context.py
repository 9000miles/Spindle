"""上下文自动压缩领域核心测试：计数、触发、选区、摘要安检、折叠替换。"""

from __future__ import annotations

from app.domain.context import (
    FoldBudget,
    count_tokens,
    fold_card,
    insert_fold,
    message_tokens,
    plan_fold,
    should_compact,
    validate_summary,
)


def _messages(n: int, per_msg: int = 200) -> list[dict[str, str]]:
    """造 n 条交替角色的消息，每条约 per_msg token。"""
    return [
        {"role": "user" if i % 2 == 0 else "assistant", "content": ("词" * per_msg) + str(i)}
        for i in range(n)
    ]


def test_test_mode_int_value(monkeypatch) -> None:
    """测试模式统一开关：不开时覆盖失效，开时读覆盖值，非法值回默认。"""
    from app.core import test_mode

    monkeypatch.delenv("SPINDLE_TEST_MODE", raising=False)
    monkeypatch.setenv("SPINDLE_TEST_FOLD_WINDOW", "500")
    # 没开总开关 → 覆盖不生效
    assert test_mode.int_value("fold_window", 128000) == 128000
    monkeypatch.setenv("SPINDLE_TEST_MODE", "1")
    assert test_mode.int_value("fold_window", 128000) == 500
    monkeypatch.setenv("SPINDLE_TEST_FOLD_WINDOW", "bad")
    assert test_mode.int_value("fold_window", 128000) == 128000


def test_count_tokens_is_precise_and_stable() -> None:
    assert count_tokens("") == 0
    assert count_tokens("hello") == 1
    assert count_tokens("你好世界") > 0
    # 同一文本多次计数必须一致（编码器进程内复用）
    assert count_tokens("重复计数测试") == count_tokens("重复计数测试")


def test_message_tokens_matches_sum() -> None:
    messages = _messages(4)
    assert len(message_tokens(messages)) == 4
    assert sum(message_tokens(messages)) == sum(count_tokens(f"{m['role']}: {m['content']}") for m in messages)


def test_should_compact_threshold() -> None:
    budget = FoldBudget(window_tokens=1000, threshold_ratio=0.8, retain_ratio=0.16)
    # 造一批消息让总 token 越过阈值
    messages = _messages(10, per_msg=100)
    assert should_compact(messages, budget)
    assert not should_compact([], budget)
    assert not should_compact([{"role": "user", "content": "短"}], budget)


def test_plan_fold_selects_old_messages_and_retains_tail() -> None:
    budget = FoldBudget(window_tokens=1000, threshold_ratio=0.8, retain_ratio=0.16)
    messages = _messages(20, per_msg=100)
    plan = plan_fold(messages, budget)
    assert plan is not None
    assert 0 < plan.fold_end < len(messages)
    assert plan.keep_from == plan.fold_end
    assert plan.tokens_before == sum(message_tokens(messages)[: plan.fold_end])
    assert plan.tokens_keep >= budget.retain_tokens * 0.5  # 尾部覆盖保留窗口


def test_plan_fold_returns_none_when_all_in_tail() -> None:
    budget = FoldBudget(window_tokens=1000, threshold_ratio=0.8, retain_ratio=0.99)
    messages = _messages(5, per_msg=10)
    assert plan_fold(messages, budget) is None


def test_plan_fold_avoids_splitting_assistant_pair() -> None:
    budget = FoldBudget(window_tokens=1000, threshold_ratio=0.8, retain_ratio=0.16)
    messages = _messages(20, per_msg=100)
    plan = plan_fold(messages, budget)
    assert plan is not None
    # 避让逻辑：keep_from 若落在 assistant 上，会一路回退到 user；
    # 因此 keep_from 要么指向 user（正常一问一答边界），要么是开头 1。
    if plan.keep_from > 1:
        assert messages[plan.keep_from]["role"] == "user"


def test_validate_summary_rejects_bad_summaries() -> None:
    assert validate_summary("", tokens_before=1000) == "摘要为空"
    assert validate_summary("   ", tokens_before=1000) == "摘要为空"
    assert validate_summary("带 <image> 标记", tokens_before=1000) == "摘要含图片标记"
    assert validate_summary("带 data:image/x", tokens_before=1000) == "摘要含图片标记"
    # 摘要卡片不比原文短 → 拒绝
    long_summary = "词" * 2000
    assert validate_summary(long_summary, tokens_before=100) == "摘要未比原文更短（膨胀保护）"


def test_validate_summary_accepts_short_text() -> None:
    assert validate_summary("用户要压缩上下文。", tokens_before=1000) is None


def test_fold_card_has_fixed_prefix() -> None:
    card = fold_card("  ## 目标：压缩  ")
    assert card.startswith("[这是自动压缩的小抄，下面是要点]")
    assert "<compacted-summary>" in card
    assert "</compacted-summary>" in card
    assert "## 目标：压缩" in card


def test_insert_fold_replaces_old_messages() -> None:
    messages = _messages(20, per_msg=100)
    plan = plan_fold(messages, FoldBudget(window_tokens=1000))
    assert plan is not None
    folded = insert_fold(messages, plan, "小抄")
    assert len(folded) == 1 + (len(messages) - plan.keep_from)
    assert folded[0]["role"] == "user"
    assert "小抄" in folded[0]["content"]
    assert folded[1:] == messages[plan.keep_from :]


def test_folded_context_has_fewer_tokens() -> None:
    messages = _messages(20, per_msg=100)
    plan = plan_fold(messages, FoldBudget(window_tokens=1000))
    assert plan is not None
    folded = insert_fold(messages, plan, "简短小抄")
    before = sum(message_tokens(messages))
    after = sum(message_tokens(folded))
    assert after < before


def test_compactor_writes_fold_events(tmp_path) -> None:
    """编排层把折叠细节写进 events 表，可从事件还原区间与摘要。"""
    from app.orchestrator.context import ContextCompactor
    from app.storage.events import EventStore

    events = EventStore(tmp_path / "state.db")
    published: list[tuple[str, dict]] = []

    def publish(type_, run_id, payload, session_id=None):
        published.append((type_, payload))
        events.append(
            project_id="p1", type=type_, run_id=run_id,
            session_id=session_id, payload=payload,
        )

    compactor = ContextCompactor(
        events=events,
        publish=publish,
        project_id="p1",
        summarize=lambda old, before: "简短小抄",
        budget=FoldBudget(window_tokens=1000),
    )
    messages = _messages(20, per_msg=100)
    folded = compactor.compact(
        messages, session_id="s1", run_id="r1", model="gpt-4o"
    )

    # 折叠改变了送模型的上下文
    assert sum(message_tokens(folded)) < sum(message_tokens(messages))
    # 两类事件各一条，字段完整
    started = events.for_type("context.fold_started", project_id="p1")
    folded_events = events.for_type("context.folded", project_id="p1")
    assert len(started) == 1 and len(folded_events) == 1
    started_payload = started[0]["payload"]
    assert started_payload["trigger"] == "auto"
    assert started_payload["model"] == "gpt-4o"
    assert started_payload["tokens_before"] > 0
    payload = folded_events[0]["payload"]
    assert payload["ref_start"] == 0
    assert payload["ref_end"] > 0
    assert payload["summary"] == "简短小抄"
    assert payload["tokens_saved"] > 0
    assert folded_events[0]["session_id"] == "s1"
    assert folded_events[0]["run_id"] == "r1"
    # 只有 folded 走广播，fold_started 不广播；publish 恰好一次
    assert len(published) == 1
    assert published[0][0] == "context.folded"
    assert published[0][1] == payload


def test_compactor_skips_when_under_threshold(tmp_path) -> None:
    """未到阈值不折叠、不写事件。"""
    from app.orchestrator.context import ContextCompactor
    from app.storage.events import EventStore

    events = EventStore(tmp_path / "state.db")
    called = []

    def fake_summarize(old, before):
        called.append(1)
        return "小抄"

    compactor = ContextCompactor(
        events=events,
        publish=lambda type_, run_id, payload, session_id=None: None,
        project_id="p1",
        summarize=fake_summarize,
        budget=FoldBudget(window_tokens=1000),
    )
    messages = _messages(2, per_msg=10)
    result = compactor.compact(messages, session_id="s1", run_id="r1", model="gpt-4o")

    assert result == messages
    assert called == []
    assert events.for_type("context.fold_started", project_id="p1") == []
