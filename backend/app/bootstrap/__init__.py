"""框架引导层：schema 校验、diff 生成与原子应用。

只做确定性工作：不调用模型、不设计组织结构、不内置任何模板。
"""

from __future__ import annotations

from app.bootstrap.schema import (
    FRAMEWORK_INVALID,
    FRAMEWORK_MISSING,
    FRAMEWORK_VALID,
    Framework,
    FrameworkError,
    Role,
    check_framework,
    load_framework,
)

__all__ = [
    "FRAMEWORK_INVALID",
    "FRAMEWORK_MISSING",
    "FRAMEWORK_VALID",
    "Framework",
    "FrameworkError",
    "Role",
    "check_framework",
    "load_framework",
]
