"""模型调用出口：把解析好的模型配置变成可调用的 Chat 模型，并提供试连。

换厂商只改配置里的 base_url 与模型 id；这里统一走 OpenAI 兼容协议。
每次调用统一在模型接入层登记 token 四元组 + 四维标签，调用方不需要关心记账。
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Iterator
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGenerationChunk, ChatResult
from langchain_openai import ChatOpenAI
from pydantic import Field

from app.domain.context import SUMMARY_INSTRUCTION, validate_summary
from app.models.config import ResolvedModel
from app.models.usage import (
    TokenUsage,
    UsageTags,
    parse_token_usage,
    record_usage,
)

PING_TIMEOUT = 20.0
# 角色运行一轮可能产出很长的工具调用参数，试连的短超时不适用
CHAT_TIMEOUT = 120.0


def _first_usage(result: ChatResult) -> dict[str, Any] | None:
    """从一次调用的返回里取 usage：优先消息上的 usage_metadata，再退回 llm_output。

    非流式 invoke 与 deepagents 的流式调用都会把 usage 挂在消息上；llm_output 是
    OpenAI 原生 usage 的兜底位置，两个地方都看，确保不漏记。
    """
    for generation in result.generations:
        message = getattr(generation, "message", None)
        metadata = getattr(message, "usage_metadata", None)
        if isinstance(metadata, dict):
            return metadata
    output = result.llm_output
    if isinstance(output, dict):
        for key in ("token_usage", "usage"):
            value = output.get(key)
            if isinstance(value, dict):
                return value
    return None


def _record(result: ChatResult, tags: UsageTags, model: str) -> None:
    """把一次调用的 usage 解析成四元组并记账；没有 usage 时记全 0，不漏账。"""
    usage = parse_token_usage(_first_usage(result))
    record_usage(usage, tags, model=model)


def _usage_from_chunks(chunks: list[ChatGenerationChunk]) -> dict[str, Any] | None:
    """流式调用没有 ChatResult，usage 挂在最后一个带 usage 的 chunk 上。

    deepagents 走 stream() 而非 invoke()，所以记账必须从流末尾的块里取。
    """
    for chunk in reversed(chunks):
        metadata = getattr(chunk.message, "usage_metadata", None)
        if isinstance(metadata, dict):
            return metadata
    return None


class SpindleChatOpenAI(ChatOpenAI):
    """保留厂商非标准字段 `reasoning_content` 的 ChatOpenAI。

    langchain_openai 明确只认 OpenAI 官方字段，会把 DeepSeek/智谱等流式返回的
    思维链丢掉，前端就看不到模型在想什么。这里只做一件事：把每个增量块里的
    reasoning_content 挂回 additional_kwargs，交给上层事件流转发。
    """

    # 四维归属标签由调用方经 to_chat_model 传入；采集点留在模型接入层内部。
    usage_tags: UsageTags = Field(default_factory=UsageTags)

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

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        result = super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
        _record(result, self.usage_tags, self.model_name)
        return result

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        result = await super()._agenerate(messages, stop=stop, run_manager=run_manager, **kwargs)
        _record(result, self.usage_tags, self.model_name)
        return result

    def _stream(self, *args: Any, **kwargs: Any) -> Iterator[ChatGenerationChunk]:
        """流式路径也要记账：deepagents 的 stream() 不走 _generate。

        成本记账与思维链保留互不干扰；流正常读完后从末尾块取 usage 记一条。
        """
        chunks: list[ChatGenerationChunk] = []
        for chunk in super()._stream(*args, **kwargs):
            chunks.append(chunk)
            yield chunk
        record_usage(
            parse_token_usage(_usage_from_chunks(chunks)),
            self.usage_tags,
            model=self.model_name,
        )

    async def _astream(self, *args: Any, **kwargs: Any) -> AsyncIterator[ChatGenerationChunk]:
        """异步流式路径同样记账，保证 invoke/stream/astream 三个出口都不漏账。"""
        chunks: list[ChatGenerationChunk] = []
        async for chunk in super()._astream(*args, **kwargs):
            chunks.append(chunk)
            yield chunk
        record_usage(
            parse_token_usage(_usage_from_chunks(chunks)),
            self.usage_tags,
            model=self.model_name,
        )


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


def to_chat_model(
    model: ResolvedModel,
    timeout: float = CHAT_TIMEOUT,
    tags: UsageTags | None = None,
) -> SpindleChatOpenAI:
    """按解析结果构造 Chat 模型；运行时与试连共用这一处，避免两套参数。

    tags 不传就是空标签，老调用方无需改动；调用方传了四维标签则每轮调用自动入账。
    """
    extra: dict[str, Any] = {}
    # 只在人显式选了档位时才传：空值等于让厂商用它自己的默认，别替厂商决定。
    if model.effort:
        extra["reasoning_effort"] = model.effort
    return SpindleChatOpenAI(
        model=model.model,
        base_url=model.base_url,
        api_key=model.api_key,
        timeout=timeout,
        temperature=0.2,
        usage_tags=tags or UsageTags(),
        # 自定义 base_url 下 langchain 默认不开流式 usage，显式打开才能记到 token。
        stream_usage=True,
        **extra,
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


def summarize(
    model: ResolvedModel,
    messages: list[dict[str, str]],
    *,
    tokens_before: int,
    tags: UsageTags | None = None,
) -> str:
    """把旧消息原样重放、末尾追加压缩指令，生成结构化摘要。

    指令放末尾 user 消息、旧消息逐字复现 → 前缀稳定，下游 KV cache 可复用；
    摘要必须过安检（纯文本 / 非空 / 严格更短），不过关直接抛异常让上层不折叠。
    """
    llm_messages: list[BaseMessage] = [
        HumanMessage(content=item["content"]) if item["role"] == "user"
        else AIMessage(content=item["content"])
        for item in messages
    ]
    llm_messages.append(HumanMessage(content=SUMMARY_INSTRUCTION))
    result = to_chat_model(model, tags=tags).invoke(llm_messages)
    summary = _text(result.content)
    rejection = validate_summary(summary, tokens_before=tokens_before)
    if rejection:
        raise ValueError(f"摘要安检未通过：{rejection}")
    return summary


__all__ = ["CHAT_TIMEOUT", "PING_TIMEOUT", "ping", "summarize", "to_chat_model"]
