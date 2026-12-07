"""时间戳：全仓统一用 UTC ISO 字符串，避免本地时区混进数据。"""

from __future__ import annotations

import datetime as dt


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
