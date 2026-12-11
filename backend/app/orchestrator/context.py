"""上下文折叠编排：每轮开始前判定是否压缩、调摘要、写事件、替换上下文。

编排层只依赖领域核心；语义摘要由模型接入层传入，本层不直接调模型。
折叠只改“送模型的消息”，messages 表原文一条不动；细节记在 events 表。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.core import test_mode
from app.domain.context import (
    FoldBudget,
    count_tokens,
    fold_card,
    insert_fold,
    plan_fold,
    should_compact,
)
from app.domain.usage import DEFAULT_WINDOW_LIMIT
from app.storage.events import EventStore


class ContextCompactor:
    """按会话折叠上下文；摘要函数由外部注入（模型接入层的 summarize）。"""

    def __init__(
        self,
        *,
        events: EventStore,
        publish: Callable[[str, str, dict[str, Any], str | None], None],
        project_id: str,
        summarize: Callable[[list[dict[str, str]], int], str],
        budget: FoldBudget | None = None,
    ) -> None:
        """budget 显式传入优先；否则按测试模式覆盖值/默认窗口构造。"""
        self._events = events
        # API 层注入的 publish 已含落库+广播，编排层只透传、不反向依赖 API 层。
        self._publish = publish
        self._project_id = project_id
        self._summarize = summarize
        # 测试模式可缩小窗口触发折叠；生产不开开关时走默认 128K。显式传入优先。
        self._budget = budget or FoldBudget(
            window_tokens=test_mode.int_value("fold_window", DEFAULT_WINDOW_LIMIT)
        )

    def compact(
        self,
        messages: list[dict[str, str]],
        *,
        session_id: str,
        run_id: str,
        model: str,
        trigger: str = "auto",
    ) -> list[dict[str, str]]:
        """需要压缩时返回折叠后的上下文，否则原样返回。

        模型调用在写事件之前、事务之外；拿到摘要后一次性写 context.folded 事件。
        """
        if not should_compact(messages, self._budget):
            return messages
        plan = plan_fold(messages, self._budget)
        if plan is None:
            return messages

        old = messages[: plan.fold_end]
        self._events.append(
            project_id=self._project_id,
            type="context.fold_started",
            session_id=session_id,
            run_id=run_id,
            payload={
                "trigger": trigger,
                "tokens_before": plan.tokens_before,
                "tokens_total": plan.tokens_total,
                "model": model,
            },
        )
        summary = self._summarize(old, plan.tokens_before)
        folded = insert_fold(messages, plan, summary)
        # 摘要卡片替换折叠区的净 token（严格小于原文，validate_summary 已守过）
        tokens_after = count_tokens(fold_card(summary))
        # 只在摘要就绪后广播折叠完成，前端才能显示卡片；fold_started 仅落库。
        self._publish(
            "context.folded",
            run_id,
            {
                "ref_start": 0,
                "ref_end": plan.fold_end,
                "tokens_before": plan.tokens_before,
                "tokens_after": tokens_after,
                "tokens_saved": plan.tokens_before - tokens_after,
                "summary": summary,
                "trigger": trigger,
                "model": model,
            },
            session_id,
        )
        return folded


__all__ = ["ContextCompactor"]
