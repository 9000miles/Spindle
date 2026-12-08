"""总指挥复盘草案运行时：一次静默模型调用产出四项复盘草案，人可编辑后确认。

沿用角色对话编排的做法（标记文本 + 兜底），不挂文件工具；草案只是给人看的初稿，
真正的 supervision.reviewed 事件由编排层在人确认后写入，模型碰不到数据库。
"""

from __future__ import annotations

from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import SystemMessage, HumanMessage

from app.domain.supervision import DECIDE_REWORK
from app.models.client import to_chat_model
from app.models.config import ResolvedModel

PROMPT = """你是这个项目的总指挥。一个任务检查不通过或被人驳回，进入上级复盘。
你要复盘四项管理问题，而不是把锅甩给执行角色。严格按下面五行输出，不要加其他文字：

任务定义：<目标、验收标准、边界是否清晰>
指派：<人选、职责、负载是否匹配>
支持：<上下文、技能、资源、依赖是否到位>
组织：<汇报关系、契约、流程是否需调整>
结论：<一句话复盘结论>

背景：任务「{title}」，验收标准「{criteria}」。
检查/驳回意见：{issues}
执行摘要：{summary}"""


def draft_review(
    model: ResolvedModel | BaseChatModel,
    *,
    title: str,
    criteria: str,
    issues: str,
    summary: str,
) -> dict[str, Any]:
    """产出四项复盘草案；模型输出不符格式时留空，由人补齐，绝不编造结论。"""
    chat_model = model if isinstance(model, BaseChatModel) else to_chat_model(model)
    prompt = PROMPT.format(
        title=title,
        criteria=criteria or "（未写）",
        issues=issues or "（无意见）",
        summary=summary or "（无摘要）",
    )
    reply = chat_model.invoke(
        [SystemMessage(content=prompt), HumanMessage(content="请给出四项复盘草案。")]
    )
    text = reply.content if isinstance(reply.content, str) else str(reply.content)
    fields = {
        "task_definition": "任务定义：",
        "assignment": "指派：",
        "support": "支持：",
        "organization": "组织：",
        "conclusion": "结论：",
    }
    result: dict[str, Any] = {key: "" for key in fields}
    for line in text.splitlines():
        line = line.strip()
        for key, label in fields.items():
            if line.startswith(label) and not result[key]:
                result[key] = line[len(label) :].strip()
    result["decision"] = DECIDE_REWORK
    return result


__all__ = ["draft_review"]
