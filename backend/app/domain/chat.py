"""会话与消息：总指挥对话的领域模型。

会话每项目唯一（type=commander）；消息是对话真相源，LLM 上下文由它重建，
不依赖框架的 checkpointer——换实现时对话历史不会丢。
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, field
from typing import Any

SESSION_COMMANDER = "commander"
ROLE_SESSION_PREFIX = "role:"
GROUP_SESSION_PREFIX = "group:"

KIND_USER = "user"
KIND_ASSISTANT = "assistant"
KIND_SYSTEM = "system"

MESSAGE_KINDS = (KIND_USER, KIND_ASSISTANT, KIND_SYSTEM)

# 单条消息最多存多少字；超出截断，避免一条巨型输出把库撑大
CONTENT_LIMIT = 40000

# OpenAI 标准的思考档位取值；具体模型支持哪几档由运行时探测决定，不在这里写死清单
EFFORT_LEVELS = ("low", "medium", "high", "max")


class ChatError(ValueError):
    """对话相关的用户可见错误。"""


def normalize_effort(value: str | None) -> str | None:
    """校验思考档位：空值表示跟随厂商默认，其余必须落在标准取值内。"""
    text = str(value or "").strip().lower()
    if not text:
        return None
    if text not in EFFORT_LEVELS:
        raise ChatError(f"未知的思考档位：{value}（可选 {' / '.join(EFFORT_LEVELS)}）")
    return text


@dataclass(frozen=True)
class Session:
    id: str
    project_id: str
    type: str
    status: str
    created_at: str
    last_active_at: str
    name: str | None = None
    # 会话级模型与思考档位：人在对话页当场选的，覆盖三级配置；空表示跟随默认。
    model_provider: str | None = None
    model_name: str | None = None
    reasoning_effort: str | None = None

    def model_override(self) -> dict[str, str] | None:
        """转成 model_config 认识的覆盖结构；没选过返回 None 表示跟随三级配置。"""
        if not self.model_provider or not self.model_name:
            return None
        return {"provider": self.model_provider, "model": self.model_name}


@dataclass(frozen=True)
class Message:
    """一条消息；payload 存结构化附加信息（工具调用、提案 id 等）。"""

    id: int
    session_id: str
    kind: str
    content: str
    run_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""

    def to_llm(self) -> dict[str, str]:
        """转成模型消息；系统消息不进上下文，它只是给人看的分隔。"""
        return {"role": "user" if self.kind == KIND_USER else "assistant", "content": self.content}


def role_session_type(role_id: str) -> str:
    """角色对话的 session type；与总指挥会话隔离，靠前缀区分。"""
    return f"{ROLE_SESSION_PREFIX}{role_id}"


def group_session_type(group_id: str) -> str:
    """群聊会话的 session type；每次 @ 点名建一个新群。"""
    return f"{GROUP_SESSION_PREFIX}{group_id}"


def group_id_from_session(session_type: str) -> str:
    """从群聊 session type 取群 id；非群聊调用是编程错误。"""
    return session_type[len(GROUP_SESSION_PREFIX) :]


def normalize_session_type(session_type: str | None) -> str:
    """API 入参归一化；空值按总指挥，角色/群聊会话要求带合法 id。"""
    value = str(session_type or "").strip()
    if not value:
        return SESSION_COMMANDER
    for prefix, label in (
        (ROLE_SESSION_PREFIX, "角色"),
        (GROUP_SESSION_PREFIX, "群聊"),
    ):
        if value.startswith(prefix) and not value[len(prefix) :].strip():
            raise ChatError(f"{label}会话缺少 id")
    return value


def new_session_id() -> str:
    return f"sess_{secrets.token_hex(6)}"


def new_run_id() -> str:
    return f"chat_{secrets.token_hex(8)}"


def normalize_content(text: str) -> str:
    """空消息没有意义；超长内容截断并标注，避免静默丢字。"""
    cleaned = (text or "").strip()
    if not cleaned:
        raise ChatError("消息内容不能为空")
    if len(cleaned) > CONTENT_LIMIT:
        return cleaned[:CONTENT_LIMIT] + "\n\n…（内容过长已截断）"
    return cleaned


def parse_payload(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}
