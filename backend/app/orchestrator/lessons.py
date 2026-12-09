"""经验审核编排：总指挥逐条审核候选，按决定写记忆/教训/丢弃。

只依赖领域层、存储层与运行时，不碰 Web 框架，也不碰数据库状态表。
三个去向都走确定性代码：模型碰不到数据库和框架文件。
"""

from __future__ import annotations

import secrets
import threading
from pathlib import Path
from typing import Any

from app.domain.lesson import (
    STATUS_DISCARDED,
    STATUS_PROPOSED,
    STATUS_RECORDED,
    TARGET_DISCARD,
    TARGET_PROJECT_LESSON,
    TARGET_ROLE_MEMORY,
    LessonDecision,
    LessonError,
)
from app.models import config as model_config
from app.runtime import memory_update
from app.storage.events import EventStore
from app.storage.lessons import LessonStore

LESSONS_FILE = ".spindle/lessons.md"
LESSON_HEADER = "# 项目教训\n\n"


class LessonServiceError(RuntimeError):
    """经验审核用户可见错误。"""


class LessonService:
    """候选审核与三个去向的确定性写入。"""

    def __init__(
        self,
        *,
        lessons: LessonStore,
        events: EventStore,
        home: Path,
        project_id: str,
        project_dir: Path,
        publish=None,
    ) -> None:
        self._lessons = lessons
        self._events = events
        self._home = home
        self._project_id = project_id
        self._project_dir = project_dir
        self._publish = publish
        self._guard = threading.Lock()

    def list(self, *, status: str | None = None, task_id: str | None = None) -> list[dict[str, Any]]:
        """审核页数据：候选 + 审核决定，按时间顺序。"""
        return self._lessons.list_candidates(
            project_id=self._project_id, status=status, task_id=task_id
        )

    def decide(
        self,
        candidate_id: str,
        *,
        target: str,
        reason: str,
        decided_by: str = "commander",
    ) -> dict[str, Any]:
        """先应用再落决策：任何失败都不留决策，候选保持 proposed 可重审。"""
        candidate = self._lessons.get_candidate(candidate_id)
        if candidate is None or candidate["project_id"] != self._project_id:
            raise LessonServiceError(f"候选不存在：{candidate_id}")
        # 提前挡掉重复审核：失败重审的前提是候选未被标记终态
        if candidate["status"] != STATUS_PROPOSED:
            raise LessonServiceError("这条候选已经审核过")
        # 决策合法性先校验，避免应用做完才发现参数无效
        try:
            LessonDecision(
                candidate_id=candidate_id, target=target, reason=reason, decided_by=decided_by
            ).validate()
        except LessonError as exc:
            raise LessonServiceError(str(exc)) from exc

        with self._guard:
            # 锁内复查：两个并发审核只有一个能进应用阶段
            current = self._lessons.get_candidate(candidate_id)
            if current is None or current["status"] != STATUS_PROPOSED:
                raise LessonServiceError("这条候选已经审核过")
            applied_run_id = ""
            final_status = STATUS_DISCARDED if target == TARGET_DISCARD else STATUS_RECORDED
            try:
                if target == TARGET_PROJECT_LESSON:
                    self._append_project_lesson(candidate["content"], reason)
                elif target == TARGET_ROLE_MEMORY:
                    applied_run_id = self._run_memory_update(candidate, reason)
            except Exception as exc:  # noqa: BLE001 - 应用失败必须给人看见，且决策不落库
                self._emit("lesson.failed", candidate, {"reason": str(exc)})
                raise LessonServiceError(f"经验应用失败：{exc}") from exc
            decision = LessonDecision(
                candidate_id=candidate_id,
                target=target,
                reason=reason,
                decided_by=decided_by,
                applied_run_id=applied_run_id,
            )
            try:
                self._lessons.finalize_decision(
                    project_id=self._project_id, decision=decision, status=final_status
                )
            except ValueError as exc:
                raise LessonServiceError(str(exc)) from exc
            self._emit("lesson.decided", candidate, {"target": target, "reason": reason})
            if target == TARGET_DISCARD:
                self._emit("lesson.discarded", candidate, {"reason": reason})
            elif target == TARGET_PROJECT_LESSON:
                self._emit("lesson.recorded", candidate, {"target": target})
            else:
                self._emit(
                    "lesson.recorded", candidate, {"target": target, "applied_run_id": applied_run_id}
                )
        return {
            "candidate_id": candidate_id,
            "target": target,
            "status": final_status,
        }

    def _append_project_lesson(self, content: str, reason: str) -> None:
        """总指挥写项目教训：追加一行，不覆盖已有教训。"""
        path = self._project_dir / LESSONS_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = path.read_text(encoding="utf-8") if path.exists() else LESSON_HEADER
        if not existing.strip():
            existing = LESSON_HEADER
        entry = f"\n- {content.strip()}（审核理由：{reason.strip()}）\n"
        path.write_text(existing.rstrip() + entry, encoding="utf-8")

    def _run_memory_update(self, candidate: dict[str, Any], reason: str) -> str:
        """起一次记忆更新 run；写边界由运行时锁死在目标角色的 MEMORY.md。"""
        resolved = model_config.resolve(
            self._home,
            project_model=model_config.read_project_model_field(self._project_dir),
        )
        memory_update.run_memory_update(
            resolved,
            project_dir=self._project_dir,
            role_id=candidate["role_id"],
            content=candidate["content"],
            reason=reason,
        )
        return f"memory_{secrets.token_hex(6)}"

    def _emit(self, type_: str, candidate: dict[str, Any], payload: dict[str, Any]) -> None:
        self._events.append(
            project_id=self._project_id,
            type=type_,
            actor_type="commander",
            task_id=candidate.get("task_id"),
            run_id=candidate.get("run_id"),
            payload={"candidate_id": candidate["id"], **payload},
        )
        if self._publish is not None:
            self._publish(
                self._project_id, type_, candidate.get("run_id"),
                {"candidate_id": candidate["id"], **payload},
            )


__all__ = ["LESSONS_FILE", "LessonService", "LessonServiceError"]
