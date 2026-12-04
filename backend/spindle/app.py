from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings
from .framework import FrameworkResult, validate_framework
from .models import (
    AuthBootstrap,
    ProjectAttach,
    ProjectCreate,
    ProjectRelocate,
    ProposalApprove,
    ProposalEdit,
    ProposalReject,
)
from .projects import ProjectError, ProjectService, list_directories
from .proposals import ProposalError, ProposalService
from .storage import Database, Workspace


def _framework_data(result: FrameworkResult) -> dict[str, Any]:
    return {
        "status": result.status,
        "errors": result.errors,
        "project": result.project,
        "organization": result.organization,
        "roles": result.roles,
    }


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    settings.ensure_dirs()
    workspace = Workspace(settings)
    db = Database(settings)
    projects = ProjectService(settings, workspace, db)
    proposal_service = ProposalService(settings, workspace, db)

    app = FastAPI(title="Spindle", version="0.1.0")
    app.state.settings = settings
    app.state.workspace = workspace
    app.state.db = db
    app.state.projects = projects
    app.state.proposals = proposal_service

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.allowed_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def local_origin_guard(request: Request, call_next):  # type: ignore[no-untyped-def]
        hostname = request.url.hostname or ""
        if hostname not in settings.allowed_hosts:
            return JSONResponse(
                {"detail": "只允许通过本机地址访问。"}, status_code=400
            )
        origin = request.headers.get("origin")
        if origin:
            parsed = urlparse(origin)
            if parsed.scheme not in ("http", "https") or parsed.hostname not in settings.allowed_hosts:
                return JSONResponse({"detail": "Origin 不被允许。"}, status_code=403)
        return await call_next(request)

    def require_token(request: Request) -> None:
        token = request.cookies.get(settings.cookie_name)
        if not token:
            authorization = request.headers.get("authorization", "")
            if authorization.lower().startswith("bearer "):
                token = authorization[7:].strip()
        if not token or not secrets.compare_digest(token, settings.token):
            raise HTTPException(status_code=401, detail="需要本地访问令牌。")

    @app.exception_handler(KeyError)
    async def not_found_handler(_: Request, exc: KeyError):  # type: ignore[no-untyped-def]
        return JSONResponse({"detail": f"资源不存在：{exc.args[0] if exc.args else ''}"}, status_code=404)

    @app.exception_handler(ProjectError)
    async def project_error_handler(_: Request, exc: ProjectError):  # type: ignore[no-untyped-def]
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(ProposalError)
    async def proposal_error_handler(_: Request, exc: ProposalError):  # type: ignore[no-untyped-def]
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/auth/bootstrap")
    def auth_bootstrap(
        request: Request,
        response: Response,
        body: AuthBootstrap | None = None,
    ) -> dict[str, bool]:
        token = body.token if body else None
        if token is None:
            authorization = request.headers.get("authorization", "")
            if authorization.lower().startswith("bearer "):
                token = authorization[7:].strip()
        if not token or not secrets.compare_digest(token, settings.token):
            raise HTTPException(status_code=401, detail="本地访问令牌无效。")
        response.set_cookie(
            settings.cookie_name,
            settings.token,
            httponly=True,
            samesite="strict",
            path="/",
            max_age=60 * 60 * 24 * 30,
        )
        return {"ok": True}

    @app.post("/api/auth/logout")
    def auth_logout(response: Response) -> dict[str, bool]:
        response.delete_cookie(settings.cookie_name, path="/")
        return {"ok": True}

    protected = [Depends(require_token)]

    @app.get("/api/auth/session", dependencies=protected)
    def auth_session() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/api/projects", dependencies=protected)
    def list_projects() -> list[dict[str, Any]]:
        return projects.list_projects()

    @app.post("/api/projects", status_code=201, dependencies=protected)
    def create_project(body: ProjectCreate) -> dict[str, Any]:
        name = body.name.strip()
        if not name:
            raise ProjectError("项目名称不能为空。")
        return projects.create_project(name, body.id)

    @app.post("/api/projects/attach", dependencies=protected)
    def attach_project(body: ProjectAttach) -> dict[str, Any]:
        return projects.attach_project(body.path, body.id)

    @app.get("/api/projects/{project_id}", dependencies=protected)
    def get_project(project_id: str) -> dict[str, Any]:
        return projects.get_project(project_id)

    @app.post("/api/projects/{project_id}/relocate", dependencies=protected)
    def relocate_project(project_id: str, body: ProjectRelocate) -> dict[str, Any]:
        return projects.relocate_project(project_id, body.path)

    @app.get("/api/fs/directories", dependencies=protected)
    def directories(path: str | None = None) -> dict[str, Any]:
        return list_directories(path)

    @app.get("/api/projects/{project_id}/commander", dependencies=protected)
    def commander(project_id: str) -> dict[str, Any]:
        project = projects.get_raw_project(project_id)
        root = workspace.project_root(project)
        session = db.get_or_create_session(project_id)
        if not root.is_dir():
            return {
                "session": session,
                "framework": {
                    "status": "unavailable",
                    "errors": ["项目路径不存在或不可读。"],
                    "project": None,
                    "organization": None,
                    "roles": [],
                },
                "pending_proposal": None,
            }
        framework = validate_framework(root, expected_id=project_id)
        pending = db.pending_proposal(project_id)
        if session["created_at"] == session["last_active_at"]:
            db.add_event(project_id, "session.created", {"session_id": session["id"]})
        return {
            "session": session,
            "framework": _framework_data(framework),
            "pending_proposal": pending,
        }

    @app.get("/api/projects/{project_id}/framework", dependencies=protected)
    def framework(project_id: str) -> dict[str, Any]:
        project = projects.get_raw_project(project_id)
        root = workspace.project_root(project)
        if not root.is_dir():
            return {
                "status": "unavailable",
                "errors": ["项目路径不存在或不可读。"],
                "project": None,
                "organization": None,
                "roles": [],
            }
        return _framework_data(validate_framework(root, expected_id=project_id))

    @app.get("/api/projects/{project_id}/organization", dependencies=protected)
    def organization(project_id: str) -> dict[str, Any]:
        return projects.organization(project_id)

    @app.post("/api/projects/{project_id}/framework/propose", dependencies=protected)
    def propose_framework(project_id: str) -> dict[str, Any]:
        return proposal_service.create_framework_proposal(project_id)

    @app.get("/api/projects/{project_id}/proposals", dependencies=protected)
    def list_proposals(project_id: str) -> list[dict[str, Any]]:
        projects.get_raw_project(project_id)
        return db.list_proposals(project_id)

    @app.get("/api/proposals/{proposal_id}", dependencies=protected)
    def get_proposal(proposal_id: str) -> dict[str, Any]:
        proposal = db.get_proposal(proposal_id)
        if proposal is None:
            raise KeyError(proposal_id)
        return proposal

    @app.patch("/api/proposals/{proposal_id}", dependencies=protected)
    def edit_proposal(proposal_id: str, body: ProposalEdit) -> dict[str, Any]:
        return proposal_service.edit_proposal(proposal_id, body.payload)

    @app.post("/api/proposals/{proposal_id}/approve", dependencies=protected)
    def approve_proposal(proposal_id: str, body: ProposalApprove | None = None) -> dict[str, Any]:
        return proposal_service.approve(proposal_id, body.reason if body else "")

    @app.post("/api/proposals/{proposal_id}/reject", dependencies=protected)
    def reject_proposal(proposal_id: str, body: ProposalReject | None = None) -> dict[str, Any]:
        return proposal_service.reject(proposal_id, body.reason if body else "")

    @app.get("/api/projects/{project_id}/events", dependencies=protected)
    def events(project_id: str, limit: int = 100) -> list[dict[str, Any]]:
        projects.get_raw_project(project_id)
        return db.list_events(project_id, max(1, min(limit, 500)))

    frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if frontend_dist.is_dir():
        dist_root = frontend_dist.resolve()
        assets = frontend_dist / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_frontend(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="接口不存在。")
            index = frontend_dist / "index.html"
            if not index.is_file():
                raise HTTPException(status_code=404, detail="前端尚未构建。")
            if full_path:
                candidate = (frontend_dist / full_path).resolve()
                try:
                    candidate.relative_to(dist_root)
                except ValueError:
                    raise HTTPException(status_code=404, detail="文件不存在。") from None
                if candidate.is_file():
                    return FileResponse(candidate)
            return FileResponse(index)

    return app
