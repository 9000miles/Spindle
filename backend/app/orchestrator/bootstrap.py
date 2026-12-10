"""bootstrap 编排：框架未建立时触发总指挥一轮，产出框架提案。

总指挥只有一套（见 app/runtime/commander.py），这里只是给它一句开场话，
与对话入口共用同一提示词、同一工具集，避免两套能力。
"""

from __future__ import annotations

from pathlib import Path

from langchain_core.messages import HumanMessage

from app.bootstrap.schema import FRAMEWORK_VALID, check_framework
from app.models import config as model_config
from app.models.config import ResolvedModel
from app.models.usage import UsageTags
from app.orchestrator.proposals import ProposalService
from app.runtime import commander


class BootstrapError(RuntimeError):
    """bootstrap 无法进行；消息直接给人看。"""


def run(
    *,
    home: Path,
    project_id: str,
    project_name: str,
    project_dir: Path,
    service: ProposalService,
) -> commander.TurnResult:
    """跑一轮 bootstrap 并落一条提案；框架已有效时拒绝执行。"""
    status, errors = check_framework(project_dir)
    if status == FRAMEWORK_VALID:
        raise BootstrapError("框架已存在且校验通过，不需要 bootstrap；如需调整请走变更提案")

    resolved: ResolvedModel = model_config.resolve(
        home, project_model=model_config.read_project_model_field(project_dir)
    )

    def propose(type_: str, files: list[dict[str, str]], reason: str) -> str:
        return service.create(
            project_id=project_id, type=type_, files=files, reason=reason
        ).id

    try:
        return commander.run_turn(
            resolved,
            project_dir=project_dir,
            messages=[HumanMessage(content=_opening(project_name, project_dir))],
            propose=propose,
            tags=UsageTags(project_id=project_id),
        )
    except BootstrapError:
        raise
    except Exception as exc:
        hint = f"；当前框架问题：{'；'.join(errors)}" if errors else ""
        raise BootstrapError(f"bootstrap 运行失败：{exc}{hint}") from exc


def _opening(project_name: str, project_dir: Path) -> str:
    return (
        f"项目名：{project_name}\n项目目录：{project_dir}\n"
        "请先看项目里有什么，再设计角色框架并提交提案。"
    )


__all__ = ["BootstrapError", "run"]
