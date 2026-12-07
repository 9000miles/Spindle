"""变更提案：模型与状态。

提案是 LLM 与框架文件之间唯一的桥：总指挥只能提交提案，人确认后由编排层应用。
"""

from __future__ import annotations

import datetime as dt
import json
import secrets
from dataclasses import dataclass
from typing import Any

from app.bootstrap.apply import FileChange

TYPE_FRAMEWORK_CREATE = "framework_create"
TYPE_FRAMEWORK_REPAIR = "framework_repair"
TYPE_ROLE_CREATE = "role_create"
TYPE_ROLE_UPDATE = "role_update"
TYPE_ORGANIZATION_UPDATE = "organization_update"

PROPOSAL_TYPES = (
    TYPE_FRAMEWORK_CREATE,
    TYPE_FRAMEWORK_REPAIR,
    TYPE_ROLE_CREATE,
    TYPE_ROLE_UPDATE,
    TYPE_ORGANIZATION_UPDATE,
)

STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
STATUS_APPLIED = "applied"
STATUS_FAILED = "failed"


class ProposalError(ValueError):
    """提案相关的用户可见错误。"""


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

    def to_changes(self) -> list[FileChange]:
        return list(self.files)


def new_proposal_id() -> str:
    return f"prop_{secrets.token_hex(8)}"


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def parse_files(raw: Any) -> tuple[FileChange, ...]:
    """把提案 payload 里的 files 解析成 FileChange，并挡住明显越界的路径。

    真正的写入校验在 apply 层，这里只保证结构合法，避免坏数据入库。
    """
    if not isinstance(raw, list) or not raw:
        raise ProposalError("提案必须包含至少一个文件变更")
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
