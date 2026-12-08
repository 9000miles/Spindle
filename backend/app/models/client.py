"""模型调用出口：把解析好的模型配置变成可调用的 Chat 模型，并提供试连。

换厂商只改配置里的 base_url 与模型 id；这里统一走 OpenAI 兼容协议。
"""

from __future__ import annotations

import time
from typing import Any

from langchain_core.outputs import ChatGenerationChunk
from langchain_openai import ChatOpenAI

from app.models.config import ResolvedModel

PING_TIMEOUT = 20.0
# 角色运行一轮可能产出很长的工具调用参数，试连的短超时不适用
CHAT_TIMEOUT = 120.0


class SpindleChatOpenAI(ChatOpenAI):
    """保留厂商非标准字段 `reasoning_content` 的 ChatOpenAI。

    langchain_openai 明确只认 OpenAI 官方字段，会把 DeepSeek/智谱等流式返回的
    思维链丢掉，前端就看不到模型在想什么。这里只做一件事：把每个增量块里的
    reasoning_content 挂回 additional_kwargs，交给上层事件流转发。
    """

    def _convert_chunk_to_generation_chunk(
        self,
        chunk: dict,
        default_chunk_class: type,
        base_generation_info: dict | None,
    ) -> ChatGenerationChunk | None:
        generation = super()._convert_chunk_to_generation_chunk(
            chunk, default_chunk_class, base_generation_info
        )
        reasoning = _reasoning_delta(chunk)
        if generation is not None and reasoning:
            generation.message.additional_kwargs["reasoning_content"] = reasoning
        return generation


def _reasoning_delta(chunk: dict) -> str:
    """取一个流式块里的思维链增量；不同厂商字段位置略有差异。"""
    choices = chunk.get("choices") or (chunk.get("chunk") or {}).get("choices") or ()
    if not choices:
        return ""
    delta = choices[0].get("delta") or {}
    for key in ("reasoning_content", "reasoning"):
        value = delta.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def to_chat_model(model: ResolvedModel, timeout: float = CHAT_TIMEOUT) -> SpindleChatOpenAI:
    """按解析结果构造 Chat 模型；运行时与试连共用这一处，避免两套参数。"""
    return SpindleChatOpenAI(
        model=model.model,
        base_url=model.base_url,
        api_key=model.api_key,
        timeout=timeout,
        temperature=0.2,
    )


def ping(model: ResolvedModel) -> dict[str, Any]:
    """试连：发一条最小请求，返回耗时与生效来源，不回传密钥。"""
    started = time.perf_counter()
    try:
        reply = to_chat_model(model, timeout=PING_TIMEOUT).invoke("ping")
    except Exception as exc:  # 厂商错误类型各异，统一转成一条可读消息
        return {
            "ok": False,
            "error": f"{model.provider}/{model.model} 调用失败：{exc}",
            **model.redacted(),
        }
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    return {
        "ok": True,
        "elapsed_ms": elapsed_ms,
        "reply": _text(reply.content)[:80],
        **model.redacted(),
    }


def _text(content: Any) -> str:
    """模型回复的 content 可能是字符串或内容块数组，统一成文本。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            block.get("text", "") if isinstance(block, dict) else str(block) for block in content
        )
    return str(content)


__all__ = ["CHAT_TIMEOUT", "PING_TIMEOUT", "ping", "to_chat_model"]
