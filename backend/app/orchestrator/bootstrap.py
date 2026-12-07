"""bootstrap 编排：解析模型 → 跑内置总指挥 → 提案入库。

编排层不直接调用模型，只经模型接入层与运行时适配层；这里负责把三者接起来。
"""

from __future__ import annotations

from pathlib import Path

from app.bootstrap.schema import check_framework
from app.models import config as model_config
from app.models.config import ResolvedModel
from app.orchestrator.proposals import ProposalService
from app.runtime.bootstrap import BootstrapResult, run_bootstrap


class BootstrapError(RuntimeError):
    """bootstrap 无法进行；消息直接给人看。"""


def run(
    *,
    home: Path,
    project_id: str,
    project_name: str,
    project_dir: Path,
    service: ProposalService,
) -> BootstrapResult:
    """跑一轮 bootstrap 并落一条提案；框架已有效时拒绝执行。"""
    status, errors = check_framework(project_dir)
    if status == "valid":
        raise BootstrapError("框架已存在且校验通过，不需要 bootstrap；如需调整请走变更提案")

    resolved: ResolvedModel = model_config.resolve(
        home, project_model=model_config.read_project_model_field(project_dir)
    )

    def propose(type_: str, files: list[dict[str, str]], reason: str) -> str:
        proposal = service.create(
            project_id=project_id,
            type=type_,
            files=files,
            reason=reason,
        )
        return proposal.id

    try:
        return run_bootstrap(
            resolved,
            project_dir,
            project_name=project_name,
            propose=propose,
        )
    except BootstrapError:
        raise
    except Exception as exc:
        hint = f"；当前框架问题：{'；'.join(errors)}" if errors else ""
        raise BootstrapError(f"bootstrap 运行失败：{exc}{hint}") from exc
