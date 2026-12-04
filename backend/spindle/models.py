from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    id: str | None = Field(default=None, max_length=64)


class ProjectAttach(BaseModel):
    path: str = Field(min_length=1)
    id: str | None = Field(default=None, max_length=64)


class ProjectRelocate(BaseModel):
    path: str = Field(min_length=1)


class AuthBootstrap(BaseModel):
    token: str = Field(min_length=1, max_length=256)


class ProposalEdit(BaseModel):
    payload: dict[str, Any]


class ProposalReject(BaseModel):
    reason: str = Field(default="", max_length=2000)


class ProposalApprove(BaseModel):
    reason: str = Field(default="", max_length=2000)


FrameworkStatus = Literal["missing", "valid", "invalid", "unavailable"]
ProposalStatus = Literal["pending", "applied", "rejected", "failed"]
ProposalType = Literal["framework_create", "framework_repair"]
