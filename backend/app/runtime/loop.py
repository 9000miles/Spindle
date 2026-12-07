"""工具循环：模型与工具之间来回，直到它不再调用工具或到达步数上限。

这是 M0 的内置实现，刻意不引入 Agent 框架：接口与将来的 DeepAgents 版一致，
调用方只看到 run() 返回的最终消息与过程事件。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.models.client import ChatReply, ModelCallError, chat
from app.models.config import ResolvedModel

MAX_STEPS = 12

ToolHandler = Callable[[dict[str, Any]], Any]


@dataclass
class ToolRun:
    """一次运行的过程记录，供 SSE 推送与排错。"""

    messages: list[dict[str, Any]]
    events: list[dict[str, Any]] = field(default_factory=list)
    final_text: str = ""

    def add(self, kind: str, **payload: Any) -> None:
        self.events.append({"kind": kind, **payload})


def run(
    model: ResolvedModel,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]],
    handlers: dict[str, ToolHandler],
    max_steps: int = MAX_STEPS,
    stop_when: Callable[[ToolRun], bool] | None = None,
) -> ToolRun:
    """跑一轮工具循环；模型不再请求工具即视为结束。

    stop_when 让调用方在工具产生关键结果后提前收工（例如已提交提案），
    避免模型继续多跑几轮白烧 token。
    """
    history = list(messages)
    run_state = ToolRun(messages=history)
    run_state.add("run.started", model=model.model, source=model.source)

    for _ in range(max_steps):
        try:
            reply: ChatReply = chat(model, history, tools=tools)
        except ModelCallError as exc:
            run_state.add("run.failed", error=str(exc))
            raise

        if reply.text:
            run_state.add("message", role="assistant", content=reply.text)

        if not reply.tool_calls:
            run_state.final_text = reply.text
            run_state.add("run.finished", steps=len(run_state.events))
            return run_state

        history.append(_assistant_turn(reply))
        for call in reply.tool_calls:
            result = _invoke(call, handlers, run_state)
            history.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": json.dumps(result, ensure_ascii=False, default=str),
                }
            )

        if stop_when is not None and stop_when(run_state):
            run_state.add("run.stopped", reason="调用方提前结束")
            return run_state

    run_state.add("run.failed", error=f"超过 {max_steps} 步仍未结束")
    raise ModelCallError(f"工具循环超过 {max_steps} 步仍未结束，请检查工具返回值是否让模型无法收敛")


def _assistant_turn(reply: ChatReply) -> dict[str, Any]:
    """把模型回复还原成 OpenAI 消息格式，工具调用要带 id。"""
    turn: dict[str, Any] = {"role": "assistant", "content": reply.text or None}
    if reply.tool_calls:
        turn["tool_calls"] = [
            {
                "id": call["id"],
                "type": "function",
                "function": {"name": call["name"], "arguments": call["arguments"]},
            }
            for call in reply.tool_calls
        ]
    return turn


def _invoke(
    call: dict[str, Any], handlers: dict[str, ToolHandler], run_state: ToolRun
) -> Any:
    """执行一次工具调用；参数解析失败与工具自身异常都变成可读结果回给模型。"""
    name = call["name"]
    run_state.add("tool.call", name=name, arguments=call["arguments"])

    handler = handlers.get(name)
    if handler is None:
        result: Any = {"error": f"未知工具 {name}"}
    else:
        try:
            args = json.loads(call["arguments"] or "{}")
        except ValueError:
            args = None
        if not isinstance(args, dict):
            result = {"error": "工具参数必须是 JSON 对象"}
        else:
            try:
                result = handler(args)
            except Exception as exc:  # 工具失败要回给模型，让它自己改
                result = {"error": str(exc)}

    run_state.add("tool.result", name=name, result=result)
    return result


__all__ = ["MAX_STEPS", "ToolHandler", "ToolRun", "run"]
