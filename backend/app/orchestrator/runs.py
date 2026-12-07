"""进行中运行的登记表：同一会话同一时刻只允许一轮对话。

刻意放在进程内存里而不是数据库：run 跑在后台线程上，进程一停线程就没了，
把状态写进库只会留下一堆永远 running 的僵尸记录。重启后真实状态就是「没有在跑」。
按 (project_id, session_type) 隔离，总指挥与角色对话可同时进行。
"""

from __future__ import annotations

import threading

from app.domain.chat import SESSION_COMMANDER


class RunBusy(RuntimeError):
    """该会话已有一轮在跑；消息直接给人看。"""


class ActiveRuns:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_session: dict[tuple[str, str], str] = {}

    def start(
        self, project_id: str, run_id: str, session_type: str = SESSION_COMMANDER
    ) -> None:
        with self._lock:
            key = (project_id, session_type)
            if key in self._by_session:
                raise RunBusy("这个对话上一轮还没结束，等它跑完再发下一条")
            self._by_session[key] = run_id

    def finish(
        self, project_id: str, run_id: str, session_type: str = SESSION_COMMANDER
    ) -> None:
        with self._lock:
            key = (project_id, session_type)
            if self._by_session.get(key) == run_id:
                del self._by_session[key]

    def current(self, project_id: str, session_type: str = SESSION_COMMANDER) -> str | None:
        with self._lock:
            return self._by_session.get((project_id, session_type))


__all__ = ["ActiveRuns", "RunBusy"]
