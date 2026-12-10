"""提案路由：生成、查看、编辑、批准、驳回。

写入磁盘只发生在 approve；其余接口都只碰数据库与 diff。
"""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import get_projects, get_settings
from app.core.config import Settings
from app.domain.project_service import ProjectService
from app.domain.proposal import Proposal
from app.orchestrator import bootstrap
from app.orchestrator.proposals import ProposalService
from app.storage.proposals import ProposalStore

router = APIRouter(tags=["proposals"])


class FileBody(BaseModel):
    path: str = Field(min_length=1)
    content: str


class CreateProposalBody(BaseModel):
    type: str = Field(min_length=1)
    files: list[FileBody] = Field(min_length=1)
    reason: str = Field(min_length=1, max_length=2000)


class EditProposalBody(BaseModel):
    files: list[FileBody] = Field(min_length=1)


class LessonEntryBody(BaseModel):
    candidate_id: str
    role_id: str
    task_id: str
    target: str
    text: str


class CreateLessonProposalBody(BaseModel):
    entries: list[LessonEntryBody] = Field(min_length=1)
    reason: str = Field(min_length=1)


class EditLessonProposalBody(BaseModel):
    entries: list[LessonEntryBody]


class DecideBody(BaseModel):
    decided_by: str = Field(default="human", max_length=120)
    reason: str | None = Field(default=None, max_length=2000)


def _store(settings: Settings = Depends(get_settings)) -> ProposalStore:
    return ProposalStore(settings.state_db)


def _service_for(
    project_id: str, store: ProposalStore, projects: ProjectService
) -> ProposalService:
    """按项目目录构造服务；目录不可用时由 resolve_dir 明确报错。"""
    return ProposalService(store, projects.resolve_dir(project_id))


def _service_by_proposal(
    proposal_id: str, store: ProposalStore, projects: ProjectService
) -> ProposalService:
    return _service_for(store.get(proposal_id).project_id, store, projects)


def _summary(proposal: Proposal) -> dict:
    return {
        "id": proposal.id,
        "project_id": proposal.project_id,
        "type": proposal.type,
        "reason": proposal.reason,
        "status": proposal.status,
        "diff": proposal.diff,
        "created_by": proposal.created_by,
        "created_at": proposal.created_at,
        "edited_at": proposal.edited_at,
        "decided_by": proposal.decided_by,
        "decided_at": proposal.decided_at,
        "error": proposal.error,
        "file_paths": [f.path for f in proposal.files],
        "entries": [asdict(e) for e in proposal.entries],
    }


def _detail(proposal: Proposal) -> dict:
    data = _summary(proposal)
    data["files"] = [{"path": f.path, "content": f.content} for f in proposal.files]
    return data


@router.post("/api/projects/{project_id}/framework/propose", status_code=201)
def propose_framework(
    project_id: str,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
    store: ProposalStore = Depends(_store),
) -> dict:
    """触发总指挥跑一轮 bootstrap，产出框架提案。模型未配置时明确报错。"""
    view = projects.get(project_id)
    project_dir = projects.resolve_dir(project_id)
    service = ProposalService(store, project_dir)
    result = bootstrap.run(
        home=settings.home,
        project_id=project_id,
        project_name=view.name,
        project_dir=project_dir,
        service=service,
    )
    return {
        "text": result.final_text,
        "proposal_id": result.proposal_id,
        "events": result.events,
        "steps": len(result.events),
    }


@router.post("/api/projects/{project_id}/lesson-proposals", status_code=201)
def create_lesson_proposal(
    project_id: str,
    body: CreateLessonProposalBody,
    projects: ProjectService = Depends(get_projects),
    store: ProposalStore = Depends(_store),
) -> dict:
    service = _service_for(project_id, store, projects)
    proposal = service.create_lesson_disposal(
        project_id,
        [e.model_dump() for e in body.entries],
        body.reason,
    )
    return _detail(proposal)


@router.patch("/api/proposals/{proposal_id}/entries")
def edit_lesson_proposal(
    proposal_id: str,
    body: EditLessonProposalBody,
    projects: ProjectService = Depends(get_projects),
    store: ProposalStore = Depends(_store),
) -> dict:
    service = _service_by_proposal(proposal_id, store, projects)
    return _detail(service.edit_entries(proposal_id, [e.model_dump() for e in body.entries]))


@router.get("/api/projects/{project_id}/proposals")
def list_proposals(
    project_id: str,
    status: str | None = Query(default=None),
    projects: ProjectService = Depends(get_projects),
    store: ProposalStore = Depends(_store),
) -> dict:
    projects.get(project_id)
    return {"proposals": [_summary(p) for p in store.list_for_project(project_id, status)]}


@router.post("/api/projects/{project_id}/proposals", status_code=201)
def create_proposal(
    project_id: str,
    body: CreateProposalBody,
    projects: ProjectService = Depends(get_projects),
    store: ProposalStore = Depends(_store),
) -> dict:
    service = _service_for(project_id, store, projects)
    proposal = service.create(
        project_id=project_id,
        type=body.type,
        files=[f.model_dump() for f in body.files],
        reason=body.reason,
    )
    return _detail(proposal)


@router.get("/api/proposals/{proposal_id}")
def get_proposal(
    proposal_id: str,
    projects: ProjectService = Depends(get_projects),
    store: ProposalStore = Depends(_store),
) -> dict:
    return _detail(store.get(proposal_id))


@router.patch("/api/proposals/{proposal_id}")
def edit_proposal(
    proposal_id: str,
    body: EditProposalBody,
    projects: ProjectService = Depends(get_projects),
    store: ProposalStore = Depends(_store),
) -> dict:
    service = _service_by_proposal(proposal_id, store, projects)
    proposal = service.edit(proposal_id, [f.model_dump() for f in body.files])
    return _detail(proposal)


@router.post("/api/proposals/{proposal_id}/approve")
def approve_proposal(
    proposal_id: str,
    body: DecideBody | None = None,
    projects: ProjectService = Depends(get_projects),
    store: ProposalStore = Depends(_store),
) -> dict:
    service = _service_by_proposal(proposal_id, store, projects)
    decided_by = (body.decided_by if body else "human") or "human"
    return _detail(service.approve(proposal_id, decided_by=decided_by))


@router.post("/api/proposals/{proposal_id}/reject")
def reject_proposal(
    proposal_id: str,
    body: DecideBody | None = None,
    projects: ProjectService = Depends(get_projects),
    store: ProposalStore = Depends(_store),
) -> dict:
    service = _service_by_proposal(proposal_id, store, projects)
    decided_by = (body.decided_by if body else "human") or "human"
    return _detail(service.reject(proposal_id, decided_by=decided_by, reason=body.reason if body else None))
