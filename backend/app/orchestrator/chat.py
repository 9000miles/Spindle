"""对话编排：一轮对话的完整流程——落库、跑总指挥、写回、推事件。

编排层不直接调模型，只经模型接入层与运行时适配层；这里负责把三者接起来。
对话在后台线程跑，HTTP 立刻返回，前端靠 SSE 跟进度。
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from app.bootstrap.schema import FRAMEWORK_VALID, check_framework
from app.core.clock import now_iso
from app.domain.chat import (
    GROUP_SESSION_PREFIX,
    KIND_ASSISTANT,
    KIND_SYSTEM,
    KIND_USER,
    ROLE_SESSION_PREFIX,
    SESSION_COMMANDER,
    ChatError,
    Message,
    Session,
)
from app.models import config as model_config
from app.models.usage import UsageTags
from app.orchestrator.context import ContextCompactor
from app.orchestrator.proposals import ProposalService
from app.runtime import commander, executor
from app.storage.chat import ChatStore
from app.storage.events import EventStore


class ChatService:
    """总指挥对话；同一项目同一时刻只允许一轮在跑。"""

    def __init__(
        self,
        *,
        store: ChatStore,
        home: Path,
        project_id: str,
        project_dir: Path,
        proposals: ProposalService,
        publish: Callable[[str, str, dict[str, Any], str | None], None],
        on_done: Callable[[str], None],
        tasks: Any | None = None,
        session_type: str = SESSION_COMMANDER,
        events: EventStore | None = None,
    ) -> None:
        self._store = store
        self._home = home
        self._project_id = project_id
        self._project_dir = project_dir
        self._proposals = proposals
        self._publish = publish
        self._on_done = on_done
        self._tasks = tasks  # 框架有效时才注入；bootstrap 阶段总指挥没有任务工具
        # 总指挥与角色共用同一套流程，靠 session_type 隔离消息流
        self._session_type = session_type
        self._events = events  # 折叠事件写同一事件流；None 时不启用自动压缩

    def send(
        self,
        content: str,
        *,
        run_id: str,
        members: list[str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> Message:
        """落一条用户消息并启动后台运行；群聊把成员写进首条消息，供后续每轮取用。

        extra 是附加到消息 payload 上的结构化信息（例如「任务被取消」的系统通知）。
        """
        session = self._store.ensure_session(self._project_id, self._session_type)
        payload: dict[str, Any] = dict(extra or {})
        if members:
            payload["members"] = members
        message = self._store.add_message(
            session_id=session.id, kind=KIND_USER, content=content, run_id=run_id,
            payload=payload or None,
        )
        self._publish("chat.queued", run_id, {"message_id": message.id}, session.id)
        thread = threading.Thread(
            target=self._run,
            args=(session.id, run_id, message),
            name=f"chat-{run_id}",
            daemon=True,
        )
        thread.start()
        return message

    def note(self, content: str, *, extra: dict[str, Any] | None = None) -> Message:
        """只落一条通知消息，不跑模型；用于总指挥正忙时留下取消通知。

        存成 user 消息是为了让总指挥下一轮能在历史里看到它（system 不进模型上下文）；
        前端据 payload.kind 把它渲染成系统提示，不会冒充用户说的话。
        """
        session = self._store.ensure_session(self._project_id, self._session_type)
        return self._store.add_message(
            session_id=session.id, kind=KIND_USER, content=content, payload=extra or None
        )

    def history(self) -> list[Message]:
        session = self.session()
        return self._store.messages(session.id) if session else []

    def session(self) -> Session | None:
        """只查不建：没有会话说明还没发过消息，不必凭空造一个。"""
        return self._store.get_session(self._project_id, self._session_type)

    def _run(self, session_id: str, run_id: str, user_message: Message) -> None:
        """后台线程主体：任何异常都要变成 chat.failed 事件与一条可见的助手消息。"""
        trace = _Trace()
        try:
            # 会话级模型/档位由人在对话页当场选，压过三级配置；没选过就是 None
            prefs = self._store.get_session(self._project_id, self._session_type)
            session_model = prefs.model_override() if prefs else None
            effort = prefs.reasoning_effort if prefs else None
            resolved = model_config.resolve(
                self._home,
                project_model=model_config.read_project_model_field(self._project_dir),
                session_model=session_model,
                effort=effort,
            )
            self._publish("chat.started", run_id, {"model": resolved.redacted()}, session_id)

            history = self._store.history_for_llm(session_id)
            # 四维标签：本轮所有模型调用共用；群聊各角色另加 role_id（见 _run_group）
            usage_tags = UsageTags(
                project_id=self._project_id, session_id=session_id
            )
            # 每轮开始前自动折叠：只改送模型的上下文，messages 表原文不动。
            # 用本轮已解析的模型与四维标签，和正文调用保持同一套模型/计费口径；
            # 折叠失败不该让整轮对话崩掉，退回原历史继续跑（下一步靠 usage 校准）。
            if self._events:
                from app.models.client import summarize as summarize_messages

                compactor = ContextCompactor(
                    events=self._events,
                    publish=self._publish,
                    project_id=self._project_id,
                    summarize=lambda msgs, before: summarize_messages(
                        resolved, msgs, tokens_before=before, tags=usage_tags
                    ),
                )
                try:
                    history = compactor.compact(
                        history,
                        session_id=session_id,
                        run_id=run_id,
                        model=resolved.model,
                    )
                except Exception as exc:  # noqa: BLE001 - 摘要失败降级，不阻断对话
                    self._publish(
                        "context.fold_failed", run_id, {"error": str(exc)}, session_id
                    )
            messages = _to_langchain(history, fallback=user_message)

            def on_event(event: dict[str, Any]) -> None:
                trace.record(event)
                self._forward(run_id, event, session_id)
            proposal_id: str | None = None
            proposal_ids: list[str] = []
            if self._session_type.startswith(GROUP_SESSION_PREFIX):
                self._run_group(session_id, run_id, messages, resolved, session_model, effort)
                return
            if self._session_type.startswith(ROLE_SESSION_PREFIX):
                # 角色会话用角色自己的提示词，不能顶着总指挥人格回答。
                role_id = self._session_type[len(ROLE_SESSION_PREFIX) :]
                from app.bootstrap.schema import load_framework

                role = load_framework(self._project_dir).role(role_id)
                # 编排用项目级模型（上面已解析），正文用角色级模型，职责不同。
                decision = commander.orchestrate_role_turn(
                    resolved,
                    project_dir=self._project_dir,
                    role_id=role_id,
                    messages=messages,
                    tags=usage_tags,
                )
                self._sync_notice(decision.sync_notice, role_id, run_id)
                resolved = model_config.resolve(
                    self._home,
                    project_model=model_config.read_project_model_field(self._project_dir),
                    role_model=(role.definition.get("model") if role else None) or "inherit",
                    session_model=session_model,
                    effort=effort,
                )
                text = executor.run_dialog(
                    resolved,
                    project_dir=self._project_dir,
                    role_id=role_id,
                    messages=messages,
                    directive=decision.directive,
                    tasks=self._tasks,
                    tags=UsageTags(
                        project_id=self._project_id,
                        role_id=role_id,
                        session_id=session_id,
                    ),
                    on_event=on_event,
                )
            else:
                turn = commander.run_turn(
                    resolved,
                    project_dir=self._project_dir,
                    messages=messages,
                    propose=self._propose,
                    tasks=self._tasks,
                    tags=usage_tags,
                    on_event=on_event,
                )
                proposal_id = turn.proposal_id
                proposal_ids = turn.proposal_ids
                text = turn.final_text
            text = text or "（这一轮没有输出）"
            payload: dict[str, Any] = {}
            # 产品兜底（Issue #16）：模型可能没调 create_task 就声称建好了任务并编一个 ID。
            # 正文里出现的 task_xxx 若库里根本不存在，就把这段幻觉改写成人话，
            # 免得用户拿着假 ID 去查详情、扑个空还不知道为什么。
            text, fabricated = self._check_task_ids(text)
            if fabricated:
                payload["error"] = "fabricated_task_id"
            if proposal_id:
                payload["proposal_id"] = proposal_id
            if proposal_ids:
                payload["proposal_ids"] = proposal_ids
            # 思考与工具调用随消息一起落库：刷新页面后仍能回看这一轮怎么想的、动了哪些工具
            trace_payload = trace.payload()
            if trace_payload:
                payload["trace"] = trace_payload
            assistant = self._store.add_message(
                session_id=session_id,
                kind=KIND_ASSISTANT,
                content=text,
                run_id=run_id,
                payload=payload or None,
            )
            self._publish(
                "chat.finished",
                run_id,
                {
                    "message_id": str(assistant.id),
                    "text": text,
                    "proposal_id": proposal_id,
                    "proposal_ids": proposal_ids,
                    "trace": trace_payload,
                    "framework_status": check_framework(self._project_dir)[0],
                    **({"error": payload["error"]} if "error" in payload else {}),
                },
                session_id,
            )
        except Exception as exc:
            self._fail(session_id, run_id, exc)
        finally:
            self._on_done(run_id)

    def _check_task_ids(self, text: str) -> tuple[str, bool]:
        """核对正文提到的 task_xxx 是否真实存在；编造的就改写并标记失败。

        原文仍保留在改写后的正文里，trace 也不动——排查时看得到模型到底说了啥。
        bootstrap 阶段没有任务工具（self._tasks 为 None），跳过校验。
        """
        if self._tasks is None:
            return text, False
        # 真实 ID 是 task_ + 12 位十六进制；编造的往往位数不对（如 issue 里那条只有 10 位），
        # 所以要放宽匹配，凡是 task_ 开头的像 ID 的串都查一遍，查不到就是编的。
        ids = sorted(set(re.findall(r"task_[0-9a-zA-Z]{6,}", text)))
        fabricated = [task_id for task_id in ids if not self._tasks.exists(task_id)]
        if not fabricated:
            return text, False
        notice = (
            "⚠️ 上面这条回复里提到的任务 ID 实际并不存在——总指挥并没有真正建出这些任务，"
            "请不要按这些 ID 去找。请直接回复「请创建任务……」重试。"
        )
        return f"{text}\n\n{notice}", True

    def _run_group(
        self,
        session_id: str,
        run_id: str,
        messages: list[BaseMessage],
        resolved: Any,
        session_model: dict[str, str] | None = None,
        effort: str | None = None,
    ) -> None:
        """群聊一轮：总指挥主持 → 每个被点名角色各回一条带署名的正文。

        每条消息单独推 chat.turn，前端逐条追加；最后统一 chat.finished 收尾，
        这样一轮里多角色回复不会互相覆盖，也不会把 running 提前关掉。
        """
        from app.bootstrap.schema import load_framework

        members = self._store.group_members(session_id)
        framework = load_framework(self._project_dir)
        members = [rid for rid in members if framework.role(rid) is not None]
        if not members:
            raise ChatError("群聊没有有效成员")

        decision = commander.orchestrate_group_turn(
            resolved,
            project_dir=self._project_dir,
            role_ids=members,
            messages=messages,
            tags=UsageTags(project_id=self._project_id, session_id=session_id),
        )
        self._publish(
            "chat.turn",
            run_id,
            self._message_payload(
                self._store.add_message(
                    session_id=session_id,
                    kind=KIND_SYSTEM,
                    content=f"[总指挥] {decision.host_notice}",
                    run_id=run_id,
                    payload={"kind": "group_host"},
                )
            ),
            session_id,
        )
        for role_id in members:
            role = framework.role(role_id)
            role_model = model_config.resolve(
                self._home,
                project_model=model_config.read_project_model_field(self._project_dir),
                role_model=(role.definition.get("model") if role else None) or "inherit",
                session_model=session_model,
                effort=effort,
            )
            text = executor.run_dialog(
                role_model,
                project_dir=self._project_dir,
                role_id=role_id,
                messages=messages,
                directive=decision.directives.get(role_id, ""),
                tasks=self._tasks,
                tags=UsageTags(
                    project_id=self._project_id,
                    role_id=role_id,
                    session_id=session_id,
                ),
                on_event=None,  # 群聊不流式拼接正文，逐条落消息更清晰
            )
            message = self._store.add_message(
                session_id=session_id,
                kind=KIND_ASSISTANT,
                content=text or "（这一轮没有输出）",
                run_id=run_id,
                payload={"who": role_id, "who_title": role.title if role else role_id},
            )
            self._publish("chat.turn", run_id, self._message_payload(message), session_id)
        # 群聊正文已逐条推送，finished 只负责关掉 running，不再追加一条空消息。
        self._publish(
            "chat.finished",
            run_id,
            {"message_id": None, "text": "", "framework_status": check_framework(self._project_dir)[0]},
            session_id,
        )

    def _message_payload(self, message: Message) -> dict[str, Any]:
        """一条落库消息转成事件 payload；群聊逐条推送时复用。"""
        return {
            "message_id": str(message.id),
            "kind": message.kind,
            "content": message.content,
            "payload": message.payload,
            "created_at": message.created_at,
        }

    def _sync_notice(self, notice: str, role_id: str, run_id: str) -> None:
        """把本轮编排的同步提示落到总指挥会话：只给提示，不含角色正文。

        总指挥页据此知道"这轮让谁处理、为什么"，但看不到角色的完整回复——
        完整回复只留在被点名角色的会话里。
        """
        if not notice.strip():
            return
        session = self._store.ensure_session(self._project_id, SESSION_COMMANDER)
        message = self._store.add_message(
            session_id=session.id,
            kind=KIND_SYSTEM,
            content=f"[{role_id}] {notice}",
            run_id=run_id,
            payload={"kind": "orchestration_sync", "role_id": role_id},
        )
        self._publish(
            "chat.sync",
            run_id,
            {"message_id": str(message.id), "role_id": role_id, "text": notice},
            session.id,  # 同步提示属总指挥会话，角色页收不到
        )

    def _propose(self, type_: str, files: list[dict[str, str]], reason: str) -> str:
        proposal = self._proposals.create(
            project_id=self._project_id, type=type_, files=files, reason=reason
        )
        return proposal.id

    def _forward(self, run_id: str, event: dict[str, Any], session_id: str) -> None:
        """把运行时事件转成对外事件；工具结果截断，避免事件流被长输出撑爆。"""
        kind = event.get("kind")
        if kind == "thinking.delta":
            self._publish("chat.thinking", run_id, {"text": event.get("content") or ""}, session_id)
        elif kind == "message.delta":
            self._publish("chat.delta", run_id, {"text": event.get("content") or ""}, session_id)
        elif kind == "tool.call":
            self._publish(
                "chat.tool",
                run_id,
                {"tool": event.get("name"), "arguments": event.get("arguments") or {}},
                session_id,
            )
        elif kind == "tool.result":
            self._publish(
                "chat.tool",
                run_id,
                {
                    "tool": event.get("name"),
                    "result": _clip(str(event.get("result") or "")),
                },
                session_id,
            )

    def _fail(self, session_id: str, run_id: str, exc: Exception) -> None:
        """失败也要留一条助手消息，否则人看到的是自己说了话却没有任何回应。"""
        kind = "model_not_configured" if isinstance(exc, model_config.ModelNotConfigured) else "run_failed"
        text = f"这一轮没能完成：{exc}"
        try:
            assistant = self._store.add_message(
                session_id=session_id,
                kind=KIND_ASSISTANT,
                content=text,
                run_id=run_id,
                payload={"error": kind},
            )
            message_id = str(assistant.id)
        except Exception:  # pragma: no cover - 库都写不进去时只能靠事件
            message_id = None
        self._publish(
            "chat.failed", run_id, {"error": str(exc), "kind": kind, "message_id": message_id},
            session_id,
        )


class _Trace:
    """一轮运行中「想了什么、动了哪些工具」的有序记录。

    只存给人看的精简形态：连续的思维链合并成一步，工具按调用顺序记录结果。
    随助手消息一起落库，刷新页面后仍能回看这一轮的过程。
    """

    def __init__(self) -> None:
        self._steps: list[dict[str, Any]] = []

    def record(self, event: dict[str, Any]) -> None:
        kind = event.get("kind")
        if kind == "thinking.delta":
            text = str(event.get("content") or "")
            if not text:
                return
            if self._steps and self._steps[-1]["kind"] == "thinking":
                self._steps[-1]["text"] += text
            else:
                self._steps.append({"kind": "thinking", "text": text})
        elif kind == "tool.call":
            self._steps.append(
                {
                    "kind": "tool",
                    "name": event.get("name"),
                    "arguments": event.get("arguments") or {},
                }
            )
        elif kind == "tool.result":
            name = event.get("name")
            for step in reversed(self._steps):
                if step["kind"] == "tool" and step["name"] == name and "result" not in step:
                    step["result"] = _clip(str(event.get("result") or ""), 2000)
                    break

    def payload(self) -> dict[str, Any]:
        """转成落库结构；思维链过长截断，避免一条消息把库撑大。"""
        steps: list[dict[str, Any]] = []
        for step in self._steps:
            if step["kind"] == "thinking":
                steps.append({"kind": "thinking", "text": _clip(step["text"].strip(), 4000)})
            else:
                steps.append(step)
        return {"steps": steps} if steps else {}


def _to_langchain(history: list[dict[str, str]], *, fallback: Message) -> list[BaseMessage]:
    """历史转 LangChain 消息；空历史时至少要有刚写入的那条用户消息。"""
    converted: list[BaseMessage] = []
    for item in history:
        if item["role"] == "user":
            converted.append(HumanMessage(content=item["content"]))
        else:
            converted.append(AIMessage(content=item["content"]))
    if not converted:
        converted.append(HumanMessage(content=fallback.content))
    return converted


def _clip(text: str, limit: int = 4000) -> str:
    return text if len(text) <= limit else text[:limit] + "…（已截断）"


__all__ = ["ChatError", "ChatService", "now_iso"]
