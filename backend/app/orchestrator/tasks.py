"""任务编排端口：给总指挥工具用的窄接口。

编排层职责：把「建任务 + 指派 + 按执行时机调度」合成一次原子操作，
总指挥只提交结构化参数，碰不到数据库与调度器内部结构。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.bootstrap.schema import FrameworkError, load_framework
from app.domain import task as t
from app.scheduler.dispatcher import TaskDispatcher
from app.storage.tasks import TaskStore


class TaskPortError(RuntimeError):
    """任务编排的用户可见错误。"""


class TaskPort:
    """总指挥的任务工具入口；所有方法返回可序列化的 dict/list。"""

    def __init__(self, *, store: TaskStore, dispatcher: TaskDispatcher, project_dir: Path) -> None:
        self._store = store
        self._dispatcher = dispatcher
        self._project_dir = project_dir

    def list_roles(self) -> list[dict[str, str]]:
        """只用框架里的真实角色，不猜、不造默认组织。"""
        try:
            framework = load_framework(self._project_dir)
        except FrameworkError as exc:
            raise TaskPortError(f"框架校验不过：{'；'.join(exc.errors[:3])}") from exc
        return [{"id": role.id, "title": role.title} for role in framework.roles]

    def create(
        self,
        *,
        title: str,
        acceptance_criteria: str,
        assignee_role_id: str,
        reviewer_role_id: str | None = None,
        dispatch_mode: str = t.DISPATCH_NOW,
        dispatch_text: str = "",
        dispatched_by: str = "commander",
    ) -> dict[str, Any]:
        """建任务并当场指派；验收标准、执行与检查角色在这一步定下，之后冻结。

        dispatched_by 是派单人：总指挥自己派就是 "commander"，角色代派就传角色 id，
        取消任务时按它路由通知。
        """
        roles = {role["id"] for role in self.list_roles()}
        if assignee_role_id not in roles:
            raise TaskPortError(f"角色不存在：{assignee_role_id}")
        # 检查角色必须真实存在且不同于执行角色：自己查自己等于没有验收
        if reviewer_role_id is not None:
            if reviewer_role_id not in roles:
                raise TaskPortError(f"检查角色不存在：{reviewer_role_id}")
            if reviewer_role_id == assignee_role_id:
                raise TaskPortError("检查角色不能与执行角色相同")
        mode = t.normalize_dispatch_mode(dispatch_mode)
        # 模型偶尔不填派单原文；此时用标题+标准拼一段，保证详情页不空白
        text = str(dispatch_text or "").strip() or f"{title}\n\n验收标准：{acceptance_criteria}"
        task = self._store.create(
            project_id=self._dispatcher.project_id,
            title=title,
            acceptance_criteria=acceptance_criteria,
            assignee_role_id=assignee_role_id,
            reviewer_role_id=reviewer_role_id,
            dispatch_mode=mode,
            dispatch_text=text,
            dispatched_by=dispatched_by or "commander",
        )
        assigned = self._store.transition(
            project_id=self._dispatcher.project_id,
            task_id=task.id,
            target=t.ASSIGNED,
            actor_type="commander",
            actor_id=assignee_role_id,
            reason="总指挥指派",
            assignee_role_id=assignee_role_id,
        )
        self._dispatcher.dispatch(assigned)
        return {
            "id": assigned.id,
            "state": assigned.state,
            "assignee_role_id": assigned.assignee_role_id,
            "reviewer_role_id": assigned.reviewer_role_id,
            "dispatch_mode": assigned.dispatch_mode,
        }

    def list(self, state: str | None = None) -> list[dict[str, Any]]:
        """任务列表；字段收敛到前端实际要显示的几列。"""
        items = self._store.list(self._dispatcher.project_id, state=state)
        return [
            {
                "id": item.id,
                "title": item.title,
                "state": item.state,
                "assignee_role_id": item.assignee_role_id,
                "dispatch_mode": item.dispatch_mode,
                "summary": item.summary,
                "created_at": item.created_at,
            }
            for item in items
        ]


__all__ = ["TaskPort", "TaskPortError"]
