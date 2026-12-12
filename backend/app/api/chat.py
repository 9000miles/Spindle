"""对话接口：发消息、取历史、订阅事件流。

发消息立刻返回 202，运行在后台线程；前端靠 SSE 跟进度，刷新页面用历史接口补齐。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import get_projects, get_settings
from app.bootstrap.schema import FRAMEWORK_VALID, check_framework
from app.core.config import Settings
from app.domain.chat import (
    GROUP_SESSION_PREFIX,
    ROLE_SESSION_PREFIX,
    SESSION_COMMANDER,
    ChatError,
    new_run_id,
    normalize_content,
    normalize_effort,
    normalize_session_type,
)
from app.domain.project_service import ProjectService
from app.domain.task import RETRY_LIMIT, Task, is_deterministic_failure
from app.models import config as model_config
from app.models import effort as effort_probe
from app.orchestrator.chat import ChatService
from app.orchestrator.proposals import ProposalService
from app.orchestrator.runs import ActiveRuns, RunBusy
from app.orchestrator.tasks import TaskPort
from app.storage.chat import ChatStore
from app.storage.events import EventStore
from app.storage.proposals import ProposalStore
from app.storage.tasks import TaskStore

router = APIRouter(tags=["chat"])

# 进程级：进行中的对话、事件订阅者，以及后台线程需要的循环与配置
_active = ActiveRuns()
_subscribers: dict[str, set[asyncio.Queue]] = {}
_loop: asyncio.AbstractEventLoop | None = None
_settings: Settings | None = None


class SendBody(BaseModel):
    content: str = Field(min_length=1, max_length=40000)
    # 群聊首次发送带上被 @ 的角色；只取合法成员，重复值去重保序。
    members: list[str] | None = None


def configure(settings: Settings, loop: asyncio.AbstractEventLoop) -> None:
    """应用启动时注入配置与主事件循环。

    后台线程不在请求上下文里，拿不到依赖注入，必须在这里记住这两样。
    """
    global _loop, _settings
    _loop = loop
    _settings = settings


def publish(
    project_id: str,
    type_: str,
    run_id: str,
    payload: dict[str, Any],
    session_id: str | None = None,
) -> None:
    """后台线程调用：先落库再唤醒订阅者，保证轮询到终态时事件一定可重放。

    session_id 是事件的会话归属，前端 SSE 据此过滤；任务类事件没有会话，留空。
    """
    if _settings is None:  # pragma: no cover - configure 一定先于发消息
        raise RuntimeError("对话模块尚未初始化")
    event = EventStore(_settings.state_db).append(
        project_id=project_id, type=type_, run_id=run_id, session_id=session_id, payload=payload
    )
    if _loop is None:
        return
    _loop.call_soon_threadsafe(_broadcast, project_id, event)


def _broadcast(project_id: str, event: dict[str, Any]) -> None:
    for queue in list(_subscribers.get(project_id, ())):
        queue.put_nowait(event)


def _event_store(settings: Settings = Depends(get_settings)) -> EventStore:
    return EventStore(settings.state_db)


def _service(
    project_id: str,
    session_type: str = SESSION_COMMANDER,
    settings: Settings = Depends(get_settings),
    projects: ProjectService = Depends(get_projects),
) -> ChatService:
    return build_service(project_id, session_type, settings, projects)


def build_service(
    project_id: str,
    session_type: str,
    settings: Settings,
    projects: ProjectService,
) -> ChatService:
    """按项目组装一轮对话服务；依赖注入与非请求场景（取消任务通知）共用。"""
    project_dir = projects.resolve_dir(project_id)
    session_type = normalize_session_type(session_type)
    from app.api.task_runtime import dispatcher_for  # 延迟导入：注册表依赖本模块的 publish

    dispatcher = dispatcher_for(project_id, settings=settings, projects=projects)
    tasks = (
        TaskPort(
            store=TaskStore(settings.state_db),
            dispatcher=dispatcher,
            project_dir=project_dir,
        )
        if check_framework(project_dir)[0] == FRAMEWORK_VALID
        else None
    )

    def publish_for(
        type_: str, run_id: str, payload: dict[str, Any], session_id: str | None = None
    ) -> None:
        publish(project_id, type_, run_id, payload, session_id=session_id)

    def done_for(run_id: str) -> None:
        _active.finish(project_id, run_id, session_type)

    return ChatService(
        store=ChatStore(settings.state_db),
        home=settings.home,
        project_id=project_id,
        project_dir=project_dir,
        proposals=ProposalService(ProposalStore(settings.state_db), project_dir),
        tasks=tasks,
        publish=publish_for,
        on_done=done_for,
        session_type=session_type,
        events=EventStore(settings.state_db),
    )


def notify_task_cancelled(project_id: str, *, task: Task, reason: str) -> str | None:
    """任务被人取消：通知「派这个任务的人」，让它重新规划或问人为什么取消。

    派单人是总指挥（"commander"）就进总指挥会话，是某个角色就进该角色会话。
    返回本轮 run_id；对方正忙时只落消息、不起运行，返回 None。
    """
    content = (
        f"[系统] 你派出的任务「{task.title}」已被用户取消。"
        + (f"用户给的原因：{reason}。" if reason.strip() else "")
        + "请重新规划这个任务接下来怎么办；如果取消原因不清楚，先问用户觉得哪里不妥。"
    )
    return _notify_dispatcher(
        project_id, task=task, content=content, kind="task_cancelled"
    )


def notify_task_escalated(project_id: str, *, task: Task, reason: str) -> str | None:
    """任务重试用尽：通知派单人接手复盘，或交给它的上级。

    派单人是总指挥就由总指挥复盘；派单人是角色就由该角色复盘——它处理不了
    自然会往自己的上级递，这就是组织树逐级上报的落点。
    """
    # 带上真实框架状态，避免模型脑补「.spindle 未初始化」给出与项目现状矛盾的结论
    try:
        status = check_framework(ProjectService(_settings).resolve_dir(project_id))[0]
    except Exception:  # noqa: BLE001 - 取不到状态时给出未知，不让通知链路因为探测失败而中断
        status = "unknown"
    framework_note = (
        "项目框架已就绪（组织、角色、Schema 均有效），不要把它当成未初始化。"
        if status == FRAMEWORK_VALID
        else f"项目框架状态为 {status}（非就绪），复盘时请先确认元数据是否完整。"
    )
    if is_deterministic_failure(reason):
        outcome = f"执行撞上可预期且重复的失败（{reason}），重试不会改善，已直接上报"
    else:
        outcome = f"已自动重试 {RETRY_LIMIT} 次仍失败"
    content = (
        f"[系统] 你派出的任务「{task.title}」{outcome}，现在交回给你复盘。"
        f"失败原因：{reason or '（未记录）'}。已尝试 {task.attempt} 次。"
        f"{framework_note}"
        "请基于上述真实状态判断是任务定义、人选、支持资源还是组织本身的问题，给出下一步；"
        "如果这超出你的职权，交给你的上级处理。"
    )
    return _notify_dispatcher(project_id, task=task, content=content, kind="task_escalated")


def notify_task_escalated_to_superior(
    project_id: str, *, task: Task, reason: str
) -> str | None:
    """复盘决定升级：通知新的处理层级接手，正忙时只落消息不抢运行。

    task.dispatched_by 已被编排层改写为上级，直接复用派单人通知链路即可送达新层级。
    """
    content = (
        f"[系统] 任务「{task.title}」复盘后决定升级，现在交给你处理。"
        f"复盘结论：{reason or '（未记录）'}。"
        "请判断下一步；若仍超出你的职权，复盘时再交给你的上级。"
    )
    return _notify_dispatcher(
        project_id, task=task, content=content, kind="task_escalated_to_superior"
    )


def _notify_dispatcher(project_id: str, *, task: Task, content: str, kind: str) -> str | None:
    """把系统通知投递给派单人的会话；正忙时只落消息，不抢运行。"""
    if _settings is None:  # pragma: no cover - configure 一定先于任何请求
        return None
    from app.domain.chat import role_session_type

    dispatcher = task.dispatched_by or SESSION_COMMANDER
    session_type = (
        SESSION_COMMANDER if dispatcher == SESSION_COMMANDER else role_session_type(dispatcher)
    )
    extra = {"kind": kind, "task_title": task.title}
    service = build_service(project_id, session_type, _settings, ProjectService(_settings))
    run_id = new_run_id()
    try:
        _active.start(project_id, run_id, session_type)
    except RunBusy:
        service.note(content, extra=extra)  # 正忙：通知留着，对方下次说话时能看到
        return None
    try:
        service.send(content, run_id=run_id, extra=extra)
    except Exception:
        _active.finish(project_id, run_id, session_type)
        raise
    return run_id


def _validate_session(project_dir: Path, session_type: str) -> str:
    """角色会话要先确认角色真实存在，避免凭空造出一个对话对象。"""
    session_type = normalize_session_type(session_type)
    if session_type.startswith(ROLE_SESSION_PREFIX):
        from app.bootstrap.schema import load_framework

        role_id = session_type[len(ROLE_SESSION_PREFIX) :]
        if load_framework(project_dir).role(role_id) is None:
            raise ChatError(f"角色不存在：{role_id}")
    return session_type


def _validate_members(
    project_dir: Path,
    session_type: str,
    members: list[str] | None,
    store: ChatStore,
    session_id: str | None,
) -> list[str]:
    """群聊首次发送必须带合法成员；后续轮次回退读首条消息里存的成员。"""
    if not session_type.startswith(GROUP_SESSION_PREFIX):
        return []
    from app.bootstrap.schema import load_framework

    framework = load_framework(project_dir)
    valid = [rid for rid in dict.fromkeys(members or []) if framework.role(rid) is not None]
    if not valid and session_id:
        # 已有群聊追发不带 members；从首条消息取回成员，避免每轮都要求前端重传。
        stored = store.group_members(session_id)
        valid = [rid for rid in dict.fromkeys(stored) if framework.role(rid) is not None]
    if not valid:
        raise ChatError("群聊至少需要一个有效角色")
    return valid


@router.post("/api/projects/{project_id}/chat", status_code=202)
def send_message(
    project_id: str,
    body: SendBody,
    session_type: str = SESSION_COMMANDER,
    projects: ProjectService = Depends(get_projects),
    service: ChatService = Depends(_service),
    settings: Settings = Depends(get_settings),
) -> dict:
    """发一条消息给总指挥或某个角色；同一会话上一轮没跑完时明确拒绝。"""
    project_dir = projects.resolve_dir(project_id)
    session_type = _validate_session(project_dir, session_type)
    session = service.session()
    members = _validate_members(
        project_dir,
        session_type,
        body.members,
        ChatStore(settings.state_db),
        session.id if session else None,
    )
    content = normalize_content(body.content)
    run_id = new_run_id()
    try:
        _active.start(project_id, run_id, session_type)
    except RunBusy as exc:
        raise ChatError(str(exc)) from exc

    try:
        message = service.send(content, run_id=run_id, members=members)
    except Exception:
        _active.finish(project_id, run_id, session_type)
        raise
    return {
        "run": {"id": run_id, "status": "running"},
        "session_id": message.session_id,
        "message": {
            "id": str(message.id),
            "kind": message.kind,
            "content": message.content,
            "created_at": message.created_at,
        },
    }


@router.get("/api/projects/{project_id}/chat")
def current_run(
    project_id: str,
    session_type: str = SESSION_COMMANDER,
    projects: ProjectService = Depends(get_projects),
) -> dict:
    """当前是否有正在跑的对话；刷新页面时据此决定是否继续等。"""
    projects.get(project_id)
    session_type = normalize_session_type(session_type)
    run_id = _active.current(project_id, session_type)
    return {"run": {"id": run_id, "status": "running"} if run_id else None}


@router.get("/api/projects/{project_id}/messages")
def list_messages(
    project_id: str,
    session_type: str = SESSION_COMMANDER,
    projects: ProjectService = Depends(get_projects),
    service: ChatService = Depends(_service),
    events: EventStore = Depends(_event_store),
    settings: Settings = Depends(get_settings),
) -> dict:
    """会话历史；会话在首次发消息时才有，没有就返回空列表。

    同时返回事件游标：前端据此接上事件流，才不会把历史事件当成正在发生。
    """
    projects.get(project_id)
    session = service.session()
    store = ChatStore(settings.state_db)
    return {
        "session_id": session.id if session else None,
        "cursor": events.latest_id(project_id),
        "session_name": session.name if session else None,
        "members": store.group_members(session.id) if session and session_type.startswith(GROUP_SESSION_PREFIX) else [],
        "messages": [
            {
                "id": str(item.id),
                "kind": item.kind,
                "content": item.content,
                "run_id": item.run_id,
                "payload": item.payload,
                "created_at": item.created_at,
            }
            for item in (service.history() if session else [])
        ],
    }


class RenameBody(BaseModel):
    name: str = Field(min_length=1, max_length=64)


@router.put("/api/projects/{project_id}/chat/name")
def rename_session(
    project_id: str,
    body: RenameBody,
    session_type: str = SESSION_COMMANDER,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """改会话显示名；只接受群聊会话，名字去掉首尾空白。"""
    projects.get(project_id)
    session_type = normalize_session_type(session_type)
    if not session_type.startswith(GROUP_SESSION_PREFIX):
        raise ChatError("只有群聊可以改名")
    name = body.name.strip()
    if not name:
        raise ChatError("群聊名字不能为空")
    session = ChatStore(settings.state_db).rename_session(project_id, session_type, name)
    return {"session_type": session_type, "name": session.name}


@router.get("/api/projects/{project_id}/conversations")
def list_conversations(
    project_id: str,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """对话块总览：每个会话最近一条往来，供总指挥页一屏看清所有角色线程。"""
    projects.get(project_id)
    return {"conversations": ChatStore(settings.state_db).summaries(project_id)}


class SessionPrefsBody(BaseModel):
    """会话设置补丁：字段不出现＝不改，显式传 null＝回到跟随默认。"""

    provider: str | None = None
    model: str | None = None
    reasoning_effort: str | None = None


def _session_prefs(
    project_id: str,
    session_type: str,
    project_dir: Path,
    settings: Settings,
    store: ChatStore,
) -> dict[str, Any]:
    """会话当前生效的模型与档位；没发过消息时按三级配置算，前端也能先看后发。"""
    session = store.get_session(project_id, session_type)
    override = session.model_override() if session else None
    effort = session.reasoning_effort if session else None
    project_model = model_config.read_project_model_field(project_dir)
    try:
        resolved = model_config.resolve(
            settings.home,
            project_model=project_model,
            session_model=override,
            effort=effort,
        )
        current: dict[str, Any] = {
            "provider": resolved.provider,
            "model": resolved.model,
            "source": resolved.source,
        }
    except model_config.ModelNotConfigured as exc:
        # 模型没配好不该挡住设置面板：照样回可选项，让人当场选一个能用的
        current = {"provider": "", "model": "", "source": "unconfigured", "error": str(exc)}
    raw = model_config.load_raw(settings.home)
    return {
        "session_type": session_type,
        "model": current,
        "reasoning_effort": effort,
        "override": override,
        "models": [
            {"provider": item["name"], "model": name}
            for item in model_config.describe(settings.home)["providers"]
            for name in item["models"]
        ],
        "default": raw.get("default") or {},
    }


def _known_models(home: Path) -> set[tuple[str, str]]:
    """工作区配置里登记过的 (provider, model)；不在册的不让选，避免写进调不通的组合。"""
    return {
        (item["name"], name)
        for item in model_config.describe(home)["providers"]
        for name in item["models"]
    }


@router.get("/api/projects/{project_id}/chat/settings")
def get_chat_settings(
    project_id: str,
    session_type: str = SESSION_COMMANDER,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """对话页输入框旁的选择器读这个：当前生效模型、档位与可选模型清单。"""
    project_dir = projects.resolve_dir(project_id)
    return _session_prefs(
        project_id,
        normalize_session_type(session_type),
        project_dir,
        settings,
        ChatStore(settings.state_db),
    )


@router.patch("/api/projects/{project_id}/chat/settings")
def update_chat_settings(
    project_id: str,
    body: SessionPrefsBody,
    session_type: str = SESSION_COMMANDER,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """改当前会话用的模型与思考档位；下一轮对话生效，不影响别的会话。

    provider 与 model 必须成对出现：只换 provider 会留下别家厂商的模型 id。
    """
    project_dir = projects.resolve_dir(project_id)
    session_type = normalize_session_type(session_type)
    store = ChatStore(settings.state_db)
    session = store.get_session(project_id, session_type)
    if session is None:
        raise ChatError("会话不存在，先发一条消息再调整设置")

    # 没传 provider/model 就保留原值；显式传 null 才是清空回默认
    provider = session.model_provider if "provider" not in body.model_fields_set else body.provider
    model = session.model_name if "model" not in body.model_fields_set else body.model
    if (provider is None) != (model is None):
        raise ChatError("provider 与 model 必须同时给或同时清空")
    if provider and model:
        if (provider, model) not in _known_models(settings.home):
            raise ChatError(f"模型 {provider} / {model} 不在工作区配置里")

    effort = (
        session.reasoning_effort
        if "reasoning_effort" not in body.model_fields_set
        else normalize_effort(body.reasoning_effort)
    )
    store.set_prefs(
        project_id, session_type, provider=provider, model=model, effort=effort
    )
    return _session_prefs(project_id, session_type, project_dir, settings, store)


@router.get("/api/projects/{project_id}/chat/settings/efforts")
def get_chat_efforts(
    project_id: str,
    session_type: str = SESSION_COMMANDER,
    refresh: bool = False,
    projects: ProjectService = Depends(get_projects),
    settings: Settings = Depends(get_settings),
) -> dict:
    """当前会话这个模型支持哪些思考档位：现场探测一次并缓存，换模型自动重探。"""
    project_dir = projects.resolve_dir(project_id)
    session_type = normalize_session_type(session_type)
    store = ChatStore(settings.state_db)
    session = store.get_session(project_id, session_type)
    resolved = model_config.resolve(
        settings.home,
        project_model=model_config.read_project_model_field(project_dir),
        session_model=session.model_override() if session else None,
    )
    try:
        efforts, cached = effort_probe.efforts_for(
            settings.state_db, resolved, refresh=refresh
        )
    except effort_probe.EffortProbeFailed as exc:
        raise ChatError(str(exc)) from exc
    return {
        "provider": resolved.provider,
        "model": resolved.model,
        "efforts": efforts,
        "cached": cached,
    }


@router.get("/api/projects/{project_id}/events/stream")
async def stream_events(
    project_id: str,
    request: Request,
    after: int = 0,
    run_id: str | None = None,
    session_id: str | None = None,
    projects: ProjectService = Depends(get_projects),
    events: EventStore = Depends(_event_store),
) -> StreamingResponse:
    """SSE 事件流：先回放游标之后的存量事件，再推送新事件。

    游标优先取标准头 Last-Event-ID（浏览器重连会自动带），其次取 ?after=。
    session_id 给定时只推该会话的事件：无归属的系统事件也放行，让总指挥页能收到
    编排同步提示；其余会话的事件在服务端挡掉，前端不再自己维护 run_id 白名单。
    刻意不做 15 分钟上限：本地单用户，断了重连即可。
    """
    projects.get(project_id)
    last_event_id = request.headers.get("last-event-id")
    start = after
    if last_event_id and last_event_id.isdigit():
        start = max(start, int(last_event_id))
    queue: asyncio.Queue = asyncio.Queue()
    _subscribers.setdefault(project_id, set()).add(queue)

    async def frames() -> AsyncIterator[str]:
        last = start
        try:
            for event in events.after(project_id, start):
                last = event["id"]
                if event_visible(event, session_id):
                    yield _frame(event)
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if event["id"] <= last:
                    continue
                last = event["id"]
                if not event_visible(event, session_id):
                    continue
                yield _frame(event)
                if run_id and event.get("run_id") == run_id and event["type"] in (
                    "chat.finished",
                    "chat.failed",
                ):
                    break
        finally:
            subscribers = _subscribers.get(project_id)
            if subscribers is not None:
                subscribers.discard(queue)
                if not subscribers:
                    _subscribers.pop(project_id, None)

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def event_visible(event: dict[str, Any], session_id: str | None) -> bool:
    """SSE 归属过滤：只放行本会话事件与无归属的系统事件。

    session_id 为空（会话尚未建立）时只放行无归属事件，挡掉别会话的对话正文。
    """
    owner = event.get("session_id")
    if session_id is None:
        return owner is None
    return owner is None or owner == session_id


def _frame(event: dict[str, Any]) -> str:
    """帧里只放 id 与 data，事件类型在 JSON 里，前端统一走 onmessage。"""
    data = json.dumps(event, ensure_ascii=False)
    return f"id: {event['id']}\ndata: {data}\n\n"


__all__ = ["configure", "event_visible", "publish", "router"]
