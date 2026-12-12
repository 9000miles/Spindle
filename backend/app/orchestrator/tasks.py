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
        depends_on: list[str] | None = None,
    ) -> dict[str, Any]:
        """建任务并当场指派；验收标准、执行与检查角色在这一步定下，之后冻结。

        dispatched_by 是派单人：总指挥自己派就是 "commander"，角色代派就传角色 id。
        角色派活只限自己的子树，跨子树由共同上级来派——这条在编排层强制，
        不靠提示词自觉。检查角色默认就是派单人，让「结果往上级提交」成为默认行为。
        depends_on 是前置任务 id 列表：建边必须在 dispatch 之前，否则调度器会漏看屏障。
        """
        framework = self._framework()
        roles = {role.id for role in framework.roles}
        if assignee_role_id not in roles:
            raise TaskPortError(f"角色不存在：{assignee_role_id}")

        dispatcher = (dispatched_by or "commander").strip()
        if dispatcher != "commander":
            if dispatcher not in roles:
                raise TaskPortError(f"派单人不存在：{dispatcher}")
            if assignee_role_id not in framework.descendants(dispatcher):
                raise TaskPortError(
                    f"「{dispatcher}」只能给自己树下的角色派活，{assignee_role_id} 不在其子树内"
                )
            reviewer_role_id = reviewer_role_id or dispatcher

        # 检查角色必填：没有检查角色的任务提交后验收跑不起来，会永久卡在 submitted。
        # 总指挥派活时也必须明确指定，不能靠默认猜一个。
        if reviewer_role_id is None:
            raise TaskPortError("必须指定 reviewer_role_id（检查角色），先 list_roles 确认可用角色")

        # 检查角色必须真实存在且不同于执行角色：自己查自己等于没有验收
        if reviewer_role_id is not None:
            if reviewer_role_id not in roles:
                raise TaskPortError(f"检查角色不存在：{reviewer_role_id}")
            if reviewer_role_id == assignee_role_id:
                raise TaskPortError("检查角色不能与执行角色相同")
            if dispatcher != "commander" and reviewer_role_id not in (
                {dispatcher} | framework.descendants(dispatcher)
            ):
                raise TaskPortError(f"检查角色必须在自己子树内，{reviewer_role_id} 不是")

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
            dispatched_by=dispatcher,
        )
        by_role = dispatcher != "commander"
        assigned = self._store.transition(
            project_id=self._dispatcher.project_id,
            task_id=task.id,
            target=t.ASSIGNED,
            actor_type="role" if by_role else "commander",
            actor_id=dispatcher if by_role else assignee_role_id,
            reason=f"角色 {dispatcher} 指派" if by_role else "总指挥指派",
            assignee_role_id=assignee_role_id,
        )
        # 先建依赖边再 dispatch：调度器按 deps_ready 守门，边晚于 dispatch 就形同虚设。
        for dep_id in dict.fromkeys(depends_on or []):
            self._store.add_dependency(
                project_id=self._dispatcher.project_id,
                task_id=assigned.id,
                depends_on_task_id=dep_id,
            )
        self._dispatcher.dispatch(assigned)
        return {
            "id": assigned.id,
            "state": assigned.state,
            "assignee_role_id": assigned.assignee_role_id,
            "reviewer_role_id": assigned.reviewer_role_id,
            "dispatch_mode": assigned.dispatch_mode,
            "depends_on": [dep for dep in dict.fromkeys(depends_on or [])],
        }

    def _framework(self):
        """读框架；校验不过就明确报错，不退回「随便挑个角色」。"""
        try:
            return load_framework(self._project_dir)
        except FrameworkError as exc:
            raise TaskPortError(f"框架校验不过：{'；'.join(exc.errors[:3])}") from exc

    def exists(self, task_id: str) -> bool:
        """任务是否存在；供对话兜底校验回复里提到的任务 ID（Issue #16）。"""
        return self._store.get(self._dispatcher.project_id, task_id) is not None

    def list(self, state: str | None = None) -> list[dict[str, Any]]:
        """任务列表；字段收敛到前端实际要显示的几列。"""
        items = self._store.list(self._dispatcher.project_id, state=state)
        return [self._item(item) for item in items]

    def list_for_role(self, role_id: str, state: str | None = None) -> list[dict[str, Any]]:
        """角色看自己/子树任务：只看 assignee 在自己子树内的，不泄漏别人的。"""
        framework = self._framework()
        scope = {role_id} | framework.descendants(role_id)
        items = self._store.list(self._dispatcher.project_id, state=state)
        return [self._item(item) for item in items if item.assignee_role_id in scope]

    @staticmethod
    def _item(item) -> dict[str, Any]:
        """列表项的统一形状，list 与 list_for_role 共用。"""
        return {
            "id": item.id,
            "title": item.title,
            "state": item.state,
            "assignee_role_id": item.assignee_role_id,
            "depends_on": list(item.depends_on),
            "dispatch_mode": item.dispatch_mode,
            "acceptance_criteria": item.acceptance_criteria,
            "dispatch_text": item.dispatch_text,
            "summary": item.summary,
            "created_at": item.created_at,
        }

    def revise(
        self,
        *,
        task_id: str,
        actor_type: str,
        actor_id: str | None = None,
        acceptance_criteria: str | None = None,
        dispatch_text: str | None = None,
        dispatch_mode: str | None = None,
        immediate: bool = False,
        reason: str = "",
    ) -> dict[str, Any]:
        """改任务要求；immediate 时再把任务调成立即执行（插队首、不抢占）。"""
        if immediate and dispatch_mode is None:
            dispatch_mode = t.DISPATCH_NOW
        updated = self._store.revise(
            project_id=self._dispatcher.project_id,
            task_id=task_id,
            actor_type=actor_type,
            actor_id=actor_id,
            acceptance_criteria=acceptance_criteria,
            dispatch_text=dispatch_text,
            dispatch_mode=dispatch_mode,
            reason=reason,
        )
        started = False
        if immediate and updated.state == t.ASSIGNED:
            started = self._dispatcher.promote(task_id)
        return {
            "id": updated.id,
            "state": updated.state,
            "dispatch_mode": updated.dispatch_mode,
            "acceptance_criteria": updated.acceptance_criteria,
            "immediate_started": started,
        }


__all__ = ["TaskPort", "TaskPortError"]
