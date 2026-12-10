"""模型接入层 token 四元组记账与四维标签透传的针对性测试。"""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.models import client as model_client
from app.models.config import ResolvedModel
from app.models.usage import (
    GLOBAL_USAGE_PROJECT,
    MODEL_USAGE_EVENT,
    TokenUsage,
    UsageTags,
    configure_usage_ledger,
    parse_token_usage,
    query_usage,
    record_usage,
)
from app.storage.events import EventStore


@pytest.fixture(autouse=True)
def _isolated_ledger(tmp_path: Any) -> Any:
    """每条测试用独立的临时库，账本落 events 表，测试之间不互相污染。"""
    configure_usage_ledger(EventStore(tmp_path / "state.db"))
    yield


def test_parse_openai_usage_with_cache() -> None:
    """OpenAI 形状：prompt/completion + prompt_tokens_details.cached_tokens。"""
    usage = parse_token_usage(
        {
            "prompt_tokens": 100,
            "completion_tokens": 25,
            "prompt_tokens_details": {"cached_tokens": 40, "cache_write_tokens": 10},
        }
    )
    assert usage == TokenUsage(
        token_in=100, token_out=25, cache_read_tokens=40, cache_write_tokens=10
    )
    assert usage.total == 125


def test_parse_langchain_usage_metadata() -> None:
    """LangChain 形状：input_tokens + input_token_details.cache_read/creation。"""
    usage = parse_token_usage(
        {
            "input_tokens": 80,
            "output_tokens": 12,
            "input_token_details": {"cache_read": 30, "cache_creation": 5},
        }
    )
    assert usage == TokenUsage(
        token_in=80, token_out=12, cache_read_tokens=30, cache_write_tokens=5
    )


@pytest.mark.parametrize(
    "raw",
    [
        {},
        None,
        "not a dict",
        {"prompt_tokens": 10, "completion_tokens": 5},  # 缓存字段缺失
        {"input_tokens": None, "output_tokens": None},  # 字段是 None
    ],
)
def test_parse_missing_cache_defaults_to_zero(raw: Any) -> None:
    """缓存字段缺失或异常一律记 0，不报错。"""
    usage = parse_token_usage(raw)
    assert usage.cache_read_tokens == 0
    assert usage.cache_write_tokens == 0


def test_parse_bad_values_are_zero() -> None:
    """布尔、字符串、负数都归一成非负整数。"""
    usage = parse_token_usage(
        {
            "input_tokens": True,
            "output_tokens": "oops",
            "prompt_tokens_details": {"cached_tokens": -5},
        }
    )
    assert usage == TokenUsage()


def test_tags_passthrough_and_query() -> None:
    """四维标签原样写入账本，可按维度查询，缺失维度留 None。"""
    tags = UsageTags(project_id="p1", role_id="dev", task_id="t1", session_id="s1")
    record_usage(TokenUsage(10, 5, 2, 1), tags, model="m1")
    record_usage(TokenUsage(7, 3), UsageTags(project_id="p1"), model="m1")

    assert len(query_usage(project_id="p1")) == 2
    assert len(query_usage(project_id="p1", role_id="dev")) == 1
    assert len(query_usage(session_id="s1")) == 1
    assert len(query_usage(project_id="other")) == 0
    assert query_usage(session_id="s1")[0]["task_id"] == "t1"


def test_recorded_entry_shape() -> None:
    """落一条 model.usage 事件：token 四元组与四维标签进 events 表对应列。"""
    tags = UsageTags(project_id="p1", role_id="r", task_id="t", session_id="s")
    entry = record_usage(TokenUsage(10, 5, 2, 1), tags, model="gpt-x")
    assert entry["type"] == MODEL_USAGE_EVENT
    assert (
        entry["tokens_in"],
        entry["tokens_out"],
        entry["cache_read_tokens"],
        entry["cache_write_tokens"],
    ) == (10, 5, 2, 1)
    assert (entry["project_id"], entry["role_id"], entry["task_id"], entry["session_id"]) == (
        "p1",
        "r",
        "t",
        "s",
    )
    assert entry["payload"]["model"] == "gpt-x"
    # 落库后按四维查得到，证明写的是事件流而非内存
    rows = query_usage(project_id="p1", task_id="t")
    assert len(rows) == 1
    assert rows[0]["model"] == "gpt-x"


def _install_fake_response(model: Any, usage: dict[str, Any] | None) -> None:
    """替换底层 OpenAI 客户端的 create，让真实 _generate 拿到带 usage 的返回。"""
    raw = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    if usage:
        raw = {
            "prompt_tokens": usage.get("input_tokens", 0),
            "completion_tokens": usage.get("output_tokens", 0),
            "total_tokens": usage.get("total_tokens", 0),
            "prompt_tokens_details": {
                "cached_tokens": (usage.get("input_token_details") or {}).get("cache_read", 0),
                "cache_write_tokens": (usage.get("input_token_details") or {}).get("cache_creation", 0),
            },
        }

    class FakeRaw:
        """带 parse() 的假原始响应，配合 langchain-openai 的 with_raw_response.create。"""

        @staticmethod
        def parse() -> dict[str, Any]:
            return {
                "id": "chatcmpl-test",
                "model": "m",
                "object": "chat.completion",
                "created": 0,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": raw,
            }

    model.client.with_raw_response.create = lambda **kwargs: FakeRaw()


def test_chat_model_records_usage_and_tags() -> None:
    """一次真实 invoke 经过模型接入层，usage 与标签自动入账，老调用方不传标签也能用。"""
    resolved = ResolvedModel("p", "http://x", "k", "m", "global")
    tags = UsageTags(project_id="p1", role_id="dev", task_id="t1", session_id="s1")
    model = model_client.to_chat_model(resolved, tags=tags)
    _install_fake_response(
        model,
        {
            "input_tokens": 50,
            "output_tokens": 10,
            "total_tokens": 60,
            "input_token_details": {"cache_read": 20},
        },
    )

    model.invoke("hi")

    rows = query_usage(project_id="p1")
    assert len(rows) == 1
    assert rows[0]["token_in"] == 50
    assert rows[0]["token_out"] == 10
    assert rows[0]["cache_read_tokens"] == 20
    assert rows[0]["cache_write_tokens"] == 0
    assert rows[0]["role_id"] == "dev"
    assert rows[0]["session_id"] == "s1"


def test_chat_model_without_tags_defaults_empty() -> None:
    """不传标签的调用方仍能正常调用，标签全空、usage 缺失记 0。"""
    resolved = ResolvedModel("p", "http://x", "k", "m", "global")
    model = model_client.to_chat_model(resolved)
    _install_fake_response(model, None)

    model.invoke("hi")

    rows = query_usage()
    assert len(rows) == 1
    assert rows[0]["token_in"] == 0
    # 无归属调用落占位项目，不进任何真实项目的对话流
    assert rows[0]["project_id"] == GLOBAL_USAGE_PROJECT

    record_usage(TokenUsage(3, 2), UsageTags(project_id="real-project"))
    assert len(query_usage(project_id="real-project")) == 1
    assert len(query_usage(project_id=GLOBAL_USAGE_PROJECT)) == 1


def _install_fake_stream(model: Any, usage: dict[str, Any] | None) -> None:
    """替换底层流式 create，让真实 _stream 拿到带 usage 的末尾块。"""

    class FakeStream:
        """可迭代且可 with 的假流，配合 langchain-openai 的 with context_manager。"""

        def __enter__(self) -> "FakeStream":
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def __iter__(self):
            delta = {"role": "assistant", "content": "ok"}
            yield {
                "id": "chatcmpl-test",
                "object": "chat.completion.chunk",
                "created": 0,
                "model": "m",
                "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
            }
            final = {
                "id": "chatcmpl-test",
                "object": "chat.completion.chunk",
                "created": 0,
                "model": "m",
                "choices": [],
                "usage": {
                    "prompt_tokens": usage.get("input_tokens", 0),
                    "completion_tokens": usage.get("output_tokens", 0),
                    "total_tokens": usage.get("total_tokens", 0),
                    "prompt_tokens_details": {
                        "cached_tokens": (usage.get("input_token_details") or {}).get("cache_read", 0),
                    },
                },
            }
            yield final

    model.client.create = lambda **kwargs: FakeStream()


def test_chat_model_stream_records_usage() -> None:
    """真实 stream 经过模型接入层，末尾块的 usage 与标签要自动入账。"""
    resolved = ResolvedModel("p", "http://x", "k", "m", "global")
    tags = UsageTags(project_id="p1", role_id="dev", task_id="t1", session_id="s1")
    model = model_client.to_chat_model(resolved, tags=tags)
    _install_fake_stream(
        model,
        {
            "input_tokens": 60,
            "output_tokens": 15,
            "total_tokens": 75,
            "input_token_details": {"cache_read": 25},
        },
    )

    for _ in model.stream([HumanMessage(content="hi")]):
        pass

    rows = query_usage(project_id="p1")
    assert len(rows) == 1
    assert rows[0]["token_in"] == 60
    assert rows[0]["token_out"] == 15
    assert rows[0]["cache_read_tokens"] == 25
    assert rows[0]["role_id"] == "dev"
    assert rows[0]["task_id"] == "t1"
    assert rows[0]["session_id"] == "s1"
