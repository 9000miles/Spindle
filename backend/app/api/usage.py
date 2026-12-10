"""用量只读接口：当前快照与时间序列。

数据来自事件流里的 model.usage 事件（单一真相源），重启后仍可查；
聚合口径在领域核心层，这里只负责取数与装配。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_projects
from app.core.clock import now_iso
from app.domain.project_service import ProjectService
from app.domain.usage import DEFAULT_WINDOW_LIMIT, build_snapshot, history_points
from app.models.usage import query_usage

router = APIRouter(tags=["usage"])


@router.get("/api/projects/{project_id}/usage")
def get_usage(
    project_id: str,
    session_id: str | None = None,
    projects: ProjectService = Depends(get_projects),
) -> dict:
    """当前用量快照；带 session_id 时只看该会话，否则看整个项目。"""
    projects.get(project_id)
    entries = query_usage(project_id=project_id, session_id=session_id)
    snapshot = build_snapshot(entries, window_limit=DEFAULT_WINDOW_LIMIT, captured_at=now_iso())
    return snapshot.to_dict()


@router.get("/api/projects/{project_id}/usage/history")
def get_usage_history(
    project_id: str,
    session_id: str | None = None,
    projects: ProjectService = Depends(get_projects),
) -> dict:
    """用量时间序列；每条带当次增量与累计值，供详情页展示趋势。"""
    projects.get(project_id)
    entries = query_usage(project_id=project_id, session_id=session_id)
    return {"points": history_points(entries)}


__all__ = ["router"]
