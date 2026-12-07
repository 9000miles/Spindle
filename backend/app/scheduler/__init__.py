"""调度层：把已指派的任务跑起来（无 Web 框架、无模型依赖）。"""

from app.scheduler.dispatcher import DispatcherError, TaskDispatcher

__all__ = ["DispatcherError", "TaskDispatcher"]
