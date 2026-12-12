"""派单人复盘草案运行时：一次静默模型调用产出复盘初稿，人可编辑后确认。

复盘由派出这条任务的人来做（总指挥或某个角色），不是写死总指挥；提示词带上派单人身份，
让草稿视角与责任链一致。四项是可选提示，只有结论必填；草案只是给人看的初稿，
真正的 supervision.reviewed 事件由编排层在人确认后写入，模型碰不到数据库。
"""

from __future__ import annotations

from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import SystemMessage, HumanMessage

from app.domain.supervision import DECIDE_REWORK
from app.models.client import to_chat_model
from app.models.config import ResolvedModel
from app.models.usage import UsageTags

PROMPT = """你是「{dispatcher}」，这条任务是你派出去的。任务检查不通过或被人驳回，现在由你复盘。
先复盘四项管理问题，而不是把锅甩给执行角色；四项没有就说没有，不必硬凑。
严格按下面五行输出（四项可留空，结论必填），不要加其他文字：

任务定义：<目标、验收标准、边界是否清晰；没有就留空>
指派：<人选、职责、负载是否匹配；没有就留空>
支持：<上下文、技能、资源、依赖是否到位；没有就留空>
组织：<汇报关系、契约、流程是否需调整；没有就留空>
结论：<一句话复盘结论，必填>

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
    dispatcher: str = "总指挥",
    tags: UsageTags | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """产出复盘草案（四项可选、结论必填）；格式不符时留空由人补，绝不编造结论。

    timeout 比普通模型调用短：这是一次交互式请求，人点着按钮等，不能拖满 120 秒。
    """
    chat_model = (
        model
        if isinstance(model, BaseChatModel)
        else to_chat_model(model, timeout=timeout, tags=tags)
    )
    prompt = PROMPT.format(
        dispatcher=dispatcher,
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
