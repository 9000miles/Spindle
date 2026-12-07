"""角色运行时：把一次运行交给 deepagents，并转成 Spindle 自己的事件流。

这是唯一直接依赖 Agent 框架的模块。上层只看到 run() 的最终文本与事件，
框架升级、换实现都只改这里。

边界：模型可以读项目文件，但绝不能写框架文件——写一律走提案，由人确认后
由 bootstrap 层原子写入。所以这里只给只读工具，并对写操作整体设 deny。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool
from deepagents import create_deep_agent
from deepagents.backends import FilesystemBackend
from deepagents.middleware.filesystem import FilesystemMiddleware, FilesystemPermission

from app.models.client import to_chat_model
from app.models.config import ResolvedModel

# 一轮运行最多几次模型调用；超过视为不收敛，明确失败而不是无限烧 token
MAX_STEPS = 12
# 只给只读工具：写、改、删、执行 shell 一概不给，避免绕过提案
READ_TOOLS = ["ls", "read_file", "glob", "grep"]

EventSink = Callable[[dict[str, Any]], None]


@dataclass
class AgentRun:
    """一次运行的结果，供 SSE 推送与排错。"""

    final_text: str = ""
    events: list[dict[str, Any]] = field(default_factory=list)
    messages: list[BaseMessage] = field(default_factory=list)

    def add(self, kind: str, **payload: Any) -> None:
        self.events.append({"kind": kind, **payload})


def build_agent(
    model: ResolvedModel | BaseChatModel,
    *,
    project_dir: Path,
    system_prompt: str,
    tools: Sequence[BaseTool] = (),
    max_steps: int = MAX_STEPS,
):
    """按项目目录建一个只读 deepagents 实例。

    自定义 FilesystemMiddleware 会顶替默认那一份，从而只暴露 READ_TOOLS；
    permissions 再兜一层 deny，即使将来放开工具也写不进磁盘。
    """
    chat_model = model if isinstance(model, BaseChatModel) else to_chat_model(model)
    backend = FilesystemBackend(root_dir=project_dir, virtual_mode=True)
    return create_deep_agent(
        model=chat_model,
        tools=list(tools),
        system_prompt=system_prompt,
        middleware=[FilesystemMiddleware(backend=backend, tools=list(READ_TOOLS))],
        permissions=_write_permissions(),
    )


def _write_permissions() -> list[FilesystemPermission]:
    """写操作整体 deny：写框架文件只能走提案，这条兜底不依赖工具裁剪。"""
    return [FilesystemPermission(operations=["write"], paths=["/**"], mode="deny")]


def run(
    model: ResolvedModel | BaseChatModel,
    *,
    project_dir: Path,
    system_prompt: str,
    user_message: str,
    tools: Sequence[BaseTool] = (),
    max_steps: int = MAX_STEPS,
    on_event: EventSink | None = None,
) -> AgentRun:
    """跑一轮；事件边跑边推给 on_event，最终文本随结果返回。"""
    agent = build_agent(
        model, project_dir=project_dir, system_prompt=system_prompt, tools=tools, max_steps=max_steps
    )
    result = AgentRun()
    result.add("run.started", project_dir=str(project_dir))

    def emit(kind: str, **payload: Any) -> None:
        result.add(kind, **payload)
        if on_event is not None:
            on_event(result.events[-1])

    # 每次模型调用与工具执行各占一个 superstep，留一步给收尾
    config = {"recursion_limit": max_steps * 2 + 1}
    try:
        for mode, payload in agent.stream(
            {"messages": [HumanMessage(content=user_message)]},
            config=config,
            stream_mode=["messages", "updates"],
        ):
            if mode == "messages":
                _on_chunk(payload, emit)
            else:
                _on_updates(payload, result, emit)
    except Exception as exc:
        emit("run.failed", error=str(exc))
        raise

    result.final_text = _final_text(result.messages)
    emit("run.finished", steps=len(result.events))
    return result


def _on_chunk(payload: Any, emit: EventSink) -> None:
    """逐 token 的增量；只转主代理的正文，工具调用另有 updates 事件。"""
    chunk, metadata = payload
    if metadata.get("langgraph_node") != "model":
        return
    text = chunk.content if isinstance(chunk.content, str) else ""
    if text:
        emit("message.delta", role="assistant", content=text)


def _on_updates(payload: dict[str, Any], result: AgentRun, emit: EventSink) -> None:
    """每个节点跑完的完整消息；工具调用与工具结果从这里取，信息最全。"""
    for node, update in payload.items():
        if not isinstance(update, dict):
            continue
        for message in update.get("messages") or ():
            result.messages.append(message)
            if isinstance(message, AIMessage):
                for call in message.tool_calls or ():
                    emit("tool.call", name=call["name"], arguments=call.get("args") or {})
            elif isinstance(message, ToolMessage):
                emit("tool.result", name=message.name, result=str(message.content))


def _final_text(messages: list[BaseMessage]) -> str:
    """最后一条不请求工具的助手消息就是结论。"""
    for message in reversed(messages):
        if isinstance(message, AIMessage) and not message.tool_calls:
            content = message.content
            return content if isinstance(content, str) else str(content)
    return ""


__all__ = ["MAX_STEPS", "READ_TOOLS", "AgentRun", "build_agent", "run"]
