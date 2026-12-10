"""应用入口：装配路由、中间件与生命周期。

服务只监听 127.0.0.1；没有 token，所以本机校验中间件是唯一的外部入口防线。
配置由 create_app 显式注入，测试因此不需要碰真实工作区。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app import __version__
from app.api import chat as chat_api
from app.api import doctor as doctor_api
from app.api import fs as fs_api
from app.api import models as models_api
from app.api import organization as organization_api
from app.api import tasks as tasks_api
from app.api import projects as projects_api
from app.api import usage as usage_api
from app.api import proposals as proposals_api
from app.api import task_runtime
from app.api.deps import get_projects, get_settings
from app.api.security import is_allowed_origin, is_local_host
from app.bootstrap.schema import FrameworkError
from app.core.config import Settings, load_settings
from app.core.db import init_db
from app.domain.chat import ChatError
from app.domain.project import ProjectError
from app.domain.project_service import ProjectService
from app.domain.proposal import ProposalError
from app.models.config import ModelNotConfigured
from app.models.usage import configure_usage_ledger
from app.orchestrator.bootstrap import BootstrapError
from app.storage.events import EventStore


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or load_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        resolved.ensure_home()
        init_db(resolved.state_db).close()
        # token 账本指向运行时库：用量落 events 表，进程退出不丢
        configure_usage_ledger(EventStore(resolved.state_db))
        # 对话在后台线程跑，需要主循环才能把事件投递给 SSE 订阅者
        chat_api.configure(resolved, asyncio.get_running_loop())
        # 上次崩溃/断电时残留的 running 任务在这里接着跑，线程不需要请求上下文
        task_runtime.recover_all(resolved, ProjectService(resolved))
        yield

    app = FastAPI(title="Spindle", version=__version__, lifespan=lifespan)
    app.dependency_overrides[get_settings] = lambda: resolved

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        """拒绝非本机 Host 与跨站 Origin；放行不带 Origin 的本机请求。"""
        if not is_local_host(request.headers.get("host")):
            return JSONResponse({"detail": "只接受本机访问"}, status_code=403)
        if not is_allowed_origin(request.headers.get("origin")):
            return JSONResponse({"detail": "跨站请求被拒绝"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(ProjectError)
    async def project_error_handler(_: Request, exc: ProjectError) -> JSONResponse:
        """项目登记错误属于用户输入问题，用 400 回传原始消息。"""
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(ProposalError)
    async def proposal_error_handler(_: Request, exc: ProposalError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(FrameworkError)
    async def framework_error_handler(_: Request, exc: FrameworkError) -> JSONResponse:
        """框架校验失败要带上全部错误项，前端据此提示要修什么。"""
        return JSONResponse({"detail": str(exc), "errors": exc.errors}, status_code=400)

    @app.exception_handler(ModelNotConfigured)
    async def model_config_error_handler(_: Request, exc: ModelNotConfigured) -> JSONResponse:
        """模型未配置属于配置缺失，用 400 让前端引导去设置页，不回退到任何默认模型。"""
        return JSONResponse({"detail": str(exc), "code": "model_not_configured"}, status_code=400)

    @app.exception_handler(BootstrapError)
    async def bootstrap_error_handler(_: Request, exc: BootstrapError) -> JSONResponse:
        return JSONResponse({"detail": str(exc), "code": "bootstrap_failed"}, status_code=400)

    @app.exception_handler(ChatError)
    async def chat_error_handler(_: Request, exc: ChatError) -> JSONResponse:
        """对话相关的用户可见错误：空消息、上一轮没跑完等。"""
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(Exception)
    async def unhandled_error_handler(_: Request, exc: Exception) -> JSONResponse:
        """兜底：未预期的异常也要回 JSON，前端才拿得到结构化错误而非 HTML 500 页。

        原始栈只进日志、不进响应体，避免把内部路径泄露给调用方。
        """
        logging.exception("未处理的请求异常", exc_info=exc)
        return JSONResponse(
            {"detail": f"服务内部错误：{type(exc).__name__}", "code": "internal_error"},
            status_code=500,
        )

    @app.get("/api/health")
    def health() -> dict:
        return {
            "ok": True,
            "version": __version__,
            "home": str(resolved.home),
            "db": resolved.state_db.is_file(),
        }

    app.include_router(projects_api.router)
    app.include_router(doctor_api.router)
    app.include_router(proposals_api.router)
    app.include_router(models_api.router)
    app.include_router(fs_api.router)
    app.include_router(organization_api.router)
    app.include_router(chat_api.router)
    app.include_router(tasks_api.router)
    app.include_router(usage_api.router)
    return app


app = create_app()

__all__ = ["app", "create_app", "get_projects"]
