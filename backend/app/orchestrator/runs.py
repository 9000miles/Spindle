"""进行中运行的登记表：同一项目同一时刻只允许一轮对话。

刻意放在进程内存里而不是数据库：run 跑在后台线程上，进程一停线程就没了，
把状态写进库只会留下一堆永远 running 的僵尸记录。重启后真实状态就是「没有在跑」。
"""

from __future__ import annotations

import threading


class RunBusy(RuntimeError):
    """该项目已有一轮在跑；消息直接给人看。"""


class ActiveRuns:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_project: dict[str, str] = {}

    def start(self, project_id: str, run_id: str) -> None:
        with self._lock:
            if project_id in self._by_project:
                raise RunBusy("上一轮还没结束，等它跑完再发下一条")
            self._by_project[project_id] = run_id

    def finish(self, project_id: str, run_id: str) -> None:
        with self._lock:
            if self._by_project.get(project_id) == run_id:
                del self._by_project[project_id]

    def current(self, project_id: str) -> str | None:
        with self._lock:
            return self._by_project.get(project_id)


__all__ = ["ActiveRuns", "RunBusy"]
