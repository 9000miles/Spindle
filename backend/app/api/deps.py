"""FastAPI 依赖：进程级配置与项目服务。

用 lru_cache 保证一次进程只加载一份配置；测试通过 dependency_overrides 替换。
"""

from __future__ import annotations

from functools import lru_cache

from fastapi import Depends

from app.core.config import Settings, load_settings
from app.domain.project_service import ProjectService


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()


def get_projects(settings: Settings = Depends(get_settings)) -> ProjectService:
    return ProjectService(settings)
