"""模型调用出口：把解析好的模型配置变成可调用的 Chat 模型，并提供试连。

换厂商只改配置里的 base_url 与模型 id；这里统一走 OpenAI 兼容协议。
"""

from __future__ import annotations

import time
from typing import Any

from langchain_openai import ChatOpenAI

from app.models.config import ResolvedModel

PING_TIMEOUT = 20.0
# 角色运行一轮可能产出很长的工具调用参数，试连的短超时不适用
CHAT_TIMEOUT = 120.0


def to_chat_model(model: ResolvedModel, timeout: float = CHAT_TIMEOUT) -> ChatOpenAI:
    """按解析结果构造 Chat 模型；运行时与试连共用这一处，避免两套参数。"""
    return ChatOpenAI(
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
