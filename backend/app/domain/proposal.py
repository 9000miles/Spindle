"""变更提案：模型与状态。

提案是 LLM 与框架文件之间唯一的桥：总指挥只能提交提案，人确认后由编排层应用。
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from typing import Any

from app.bootstrap.apply import FileChange
from app.core.clock import now_iso
from app.domain.lesson import TARGET_DISCARD, TARGET_ROLE_MEMORY, TARGETS

TYPE_FRAMEWORK_CREATE = "framework_create"
TYPE_FRAMEWORK_REPAIR = "framework_repair"
TYPE_ROLE_CREATE = "role_create"
TYPE_ROLE_UPDATE = "role_update"
TYPE_ORGANIZATION_UPDATE = "organization_update"
# 经验处置提案：逐条定去向，确认后确定性追加，模型不再改写文本
TYPE_LESSON_DISPOSAL = "lesson_disposal"

PROPOSAL_TYPES = (
    TYPE_FRAMEWORK_CREATE,
    TYPE_FRAMEWORK_REPAIR,
    TYPE_ROLE_CREATE,
    TYPE_ROLE_UPDATE,
    TYPE_ORGANIZATION_UPDATE,
    TYPE_LESSON_DISPOSAL,
)

STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
STATUS_APPLIED = "applied"
STATUS_FAILED = "failed"


class ProposalError(ValueError):
    """提案相关的用户可见错误。"""


@dataclass(frozen=True)
class LessonEntry:
    """经验处置提案里的一条：原文 + 人定的去向，落盘时原样写入。"""

    candidate_id: str
    role_id: str
    task_id: str
    target: str
    text: str

    def validate(self) -> None:
        """去向不合法、文本为空、写角色记忆却没指定角色，都直接挡住。"""
        if self.target not in TARGETS:
            raise ProposalError(f"未知的经验去向：{self.target}")
        if not self.text.strip() and self.target != TARGET_DISCARD:
            raise ProposalError("经验条目文本不能为空")
        if self.target == TARGET_ROLE_MEMORY and not self.role_id.strip():
            raise ProposalError("写入角色记忆必须指定 role_id")


@dataclass(frozen=True)
class Proposal:
    """一条变更提案。files 是待写入内容，payload 是原始提案体。"""

    id: str
    project_id: str
    type: str
    files: tuple[FileChange, ...]
    reason: str
    diff: str
    status: str
    created_by: str
    created_at: str
    edited_at: str | None = None
    decided_by: str | None = None
    decided_at: str | None = None
    error: str | None = None
    # 经验处置条目；普通框架提案永远为空元组
    entries: tuple[LessonEntry, ...] = ()

    def to_changes(self) -> list[FileChange]:
        return list(self.files)


def new_proposal_id() -> str:
    return f"prop_{secrets.token_hex(8)}"


def parse_files(raw: Any) -> tuple[FileChange, ...]:
    """把提案 payload 里的 files 解析成 FileChange，并挡住明显越界的路径。

    lesson_disposal 的 files 为空，这里放宽到允许空列表；
    "非空框架提案至少一个文件"由 ProposalService.create 按类型校验。
    """
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        raise ProposalError("文件变更必须是列表")
    changes: list[FileChange] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ProposalError("文件变更必须是对象")
        path = item.get("path")
        content = item.get("content")
        if not isinstance(path, str) or not path.strip():
            raise ProposalError("文件变更缺少 path")
        if not isinstance(content, str):
            raise ProposalError(f"文件变更 {path} 缺少 content")
        changes.append(FileChange(path=path.strip().replace("\\", "/"), content=content))
    return tuple(changes)


def files_to_json(files: tuple[FileChange, ...]) -> str:
    return json.dumps([{"path": f.path, "content": f.content} for f in files], ensure_ascii=False)


def files_from_json(raw: str) -> tuple[FileChange, ...]:
    return parse_files(json.loads(raw))


def entries_to_json(entries: list[dict]) -> str:
    """把 API/LLM 传来的条目原样序列化，不在这里改写文本。"""
    return json.dumps(entries, ensure_ascii=False)


def entries_from_json(raw: str) -> tuple[LessonEntry, ...]:
    """从 payload 还原条目；结构坏掉时明确报错，不静默丢数据。"""
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ProposalError("经验条目数据必须是列表")
    result: list[LessonEntry] = []
    for item in data:
        if not isinstance(item, dict):
            raise ProposalError("经验条目必须是对象")
        result.append(
            LessonEntry(
                candidate_id=str(item.get("candidate_id") or ""),
                role_id=str(item.get("role_id") or ""),
                task_id=str(item.get("task_id") or ""),
                target=str(item.get("target") or ""),
                text=str(item.get("text") or ""),
            )
        )
    return tuple(result)
