"""测试模式：集中管理仅在测试时生效的临时覆盖项。

生产不设 SPINDLE_TEST_MODE 时所有覆盖失效、返回值即默认值，发布前无需清理。
所有"临时调小阈值/开关"类需求都加到这里，不散落在业务模块里。
"""

from __future__ import annotations

import os

# 总开关：只有它开启，下面的覆盖项才生效。
ENABLE_VAR = "SPINDLE_TEST_MODE"
# 覆盖项环境变量统一前缀，例如 SPINDLE_TEST_FOLD_WINDOW。
OVERRIDE_PREFIX = "SPINDLE_TEST_"
_TRUE_VALUES = {"1", "true", "yes", "on"}


def enabled() -> bool:
    """是否处于测试模式（进程启动时读一次环境变量即可）。"""
    return os.environ.get(ENABLE_VAR, "").strip().lower() in _TRUE_VALUES


def int_value(name: str, default: int) -> int:
    """读整型覆盖项：非测试模式、未设置、非法或非正数时返回默认值。

    name 为覆盖项名，实际读 SPINDLE_TEST_{name}（大写）。调用方不必自己兜底解析。
    """
    if not enabled():
        return default
    raw = os.environ.get(f"{OVERRIDE_PREFIX}{name.upper()}", "")
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return parsed if parsed > 0 else default


__all__ = ["ENABLE_VAR", "OVERRIDE_PREFIX", "enabled", "int_value"]
