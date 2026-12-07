"""OpenAI 兼容客户端：发起一次对话或一次连通性探测。

换厂商只改配置里的 base_url 与模型 id；这里的协议不变。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from openai import OpenAI

from app.models.config import ModelNotConfigured, ResolvedModel

PING_TIMEOUT = 20.0


class ModelCallError(RuntimeError):
    """调用模型失败；消息直接来自厂商，便于人判断是密钥还是网络问题。"""


@dataclass(frozen=True)
class ChatReply:
    text: str
    tool_calls: tuple[dict[str, Any], ...] = ()
    usage: dict[str, Any] = field(default_factory=dict)
    raw_message: dict[str, Any] = field(default_factory=dict)


def _client(model: ResolvedModel) -> OpenAI:
    return OpenAI(base_url=model.base_url, api_key=model.api_key, timeout=PING_TIMEOUT)


def chat(
    model: ResolvedModel,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    temperature: float = 0.2,
) -> ChatReply:
    """一次非流式对话。工具调用原样返回，由运行时决定怎么执行。"""
    if not messages:
        raise ModelCallError("messages 不能为空")
    try:
        response = _client(model).chat.completions.create(
            model=model.model,
            messages=messages,
            tools=tools or None,
            temperature=temperature,
        )
    except Exception as exc:  # 厂商错误类型各异，统一转成一条可读消息
        raise ModelCallError(f"{model.provider}/{model.model} 调用失败：{exc}") from exc

    choice = response.choices[0].message
    tool_calls = tuple(
        {
            "id": call.id,
            "name": call.function.name,
            "arguments": call.function.arguments,
        }
        for call in (choice.tool_calls or ())
    )
    return ChatReply(
        text=choice.content or "",
        tool_calls=tool_calls,
        usage=response.usage.model_dump() if response.usage else {},
        raw_message=choice.model_dump(),
    )


def ping(model: ResolvedModel) -> dict[str, Any]:
    """试连：发一条最小请求，返回耗时与生效来源，不回传密钥。"""
    started = time.perf_counter()
    try:
        reply = chat(model, [{"role": "user", "content": "ping"}], temperature=0)
    except ModelCallError as exc:
        return {"ok": False, "error": str(exc), **model.redacted()}
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    return {
        "ok": True,
        "elapsed_ms": elapsed_ms,
        "reply": reply.text[:80],
        **model.redacted(),
    }


__all__ = ["ChatReply", "ModelCallError", "ModelNotConfigured", "chat", "ping"]
