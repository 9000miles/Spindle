"""记忆更新运行时：一次只写目标角色的 MEMORY.md，不重跑任务、不产工件。

失败要抛错而不是空跑：审核已通过的经验必须真写进记忆，写不进就让人看见。
"""

from __future__ import annotations

from pathlib import Path

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from app.bootstrap.schema import MEMORY_FILE, load_framework
from app.models.client import to_chat_model
from app.models.config import ResolvedModel
from app.runtime.agent import MAX_STEPS, run

SYSTEM_PROMPT = """你是角色「{title}」的记忆维护助手。总指挥已审核通过一条经验，
请把它写进你自己的 {memory_path}。严格按下面步骤：
1. 先用 read_file 读 {memory_path}（不存在就当空）。
2. 把下面这条经验整理成一段可复用的条目（场景、问题、有效做法、适用范围），
   追加到文件末尾；保留原有内容，不要覆盖、不要重复同样的条目。
3. 用 write_file 或 edit_file 写回 {memory_path}。
4. 写完回复一句「已记录」，不要做别的事。

经验原文：
{content}

审核理由：{reason}

注意：{memory_path} 之外的任何文件都不要碰；框架元数据、项目教训都与你无关。"""


def run_memory_update(
    model: ResolvedModel | BaseChatModel,
    *,
    project_dir: Path,
    role_id: str,
    content: str,
    reason: str,
    on_event=None,
) -> str:
    """把一条已批准经验写进目标角色记忆，返回运行最终文本。"""
    framework = load_framework(project_dir)
    role = framework.role(role_id)
    if role is None:
        raise ValueError(f"角色不存在：{role_id}，无法写记忆")
    # 硬约束：只允许写目标角色自己的 MEMORY.md，越界一律拒绝
    memory_path = f".spindle/roles/{role_id}/{MEMORY_FILE}"
    chat_model = model if isinstance(model, BaseChatModel) else to_chat_model(model)
    prompt = SYSTEM_PROMPT.format(
        title=role.title,
        memory_path=memory_path,
        content=content,
        reason=reason,
    )
    result = run(
        chat_model,
        project_dir=project_dir,
        system_prompt=prompt,
        messages=[HumanMessage(content="请把这条经验写进你的记忆文件。")],
        max_steps=MAX_STEPS,
        write_paths=[memory_path],
        on_event=on_event,
    )
    return result.final_text


__all__ = ["SYSTEM_PROMPT", "run_memory_update"]
