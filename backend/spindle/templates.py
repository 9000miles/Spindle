from __future__ import annotations

from typing import Any

from .scanner import ScanResult
from .storage import dump_yaml

MEMORY_TEMPLATE = """# 角色记忆

> 这里只记录经过总指挥审核、由角色自己写入的经验。

## 经验

- 暂无。
"""

LESSONS_TEMPLATE = """# 项目教训

> 由总指挥审核后写入，供项目内所有角色参考。

## 教训

- 暂无。
"""


def _artifact_roots(scan: ScanResult) -> dict[str, str]:
    if scan.kind == "software":
        roots = {"src": "src/", "tests": "tests/"}
        if scan.signals.get("has_docs") or scan.signals.get("readme"):
            roots["docs"] = "docs/"
        return roots
    return {"docs": "docs/"}


def _executor_profile(scan: ScanResult) -> dict[str, Any]:
    if scan.kind == "software":
        return {
            "id": "executor",
            "title": "开发工程师",
            "name": "开发工程师",
            "mission": "按任务要求实现代码与测试，提交可复现、可验收的工件。",
            "responsibilities": [
                "理解任务目标、验收标准与写边界",
                "在 src/ 与 tests/ 中实现和修订工件",
                "运行项目已有的检查手段并提交自检报告",
            ],
            "write": ["src/**", "tests/**"],
            "provides": ["可运行、可测试的代码工件", "自检报告"],
        }
    if scan.kind == "docs":
        return {
            "id": "executor",
            "title": "文档工程师",
            "name": "文档工程师",
            "mission": "按任务要求产出结构清晰、可验收的文档工件。",
            "responsibilities": [
                "理解任务目标、读者与验收标准",
                "在 docs/ 中产出与修订文档",
                "提交自检报告与未解决问题",
            ],
            "write": ["docs/**"],
            "provides": ["可供审阅的文档工件", "自检报告"],
        }
    return {
        "id": "executor",
        "title": "执行角色",
        "name": "执行角色",
        "mission": "在职责边界内完成分配的任务，提交可验收的工件。",
        "responsibilities": [
            "理解任务目标与验收标准",
            "在写边界内产出与修订工件",
            "提交自检报告与未解决问题",
        ],
        "write": ["docs/**"],
        "provides": ["任务工件", "自检报告"],
    }


def _role_yaml(
    role_id: str,
    title: str,
    role_type: str,
    mission: str,
    responsibilities: list[str],
    write: list[str],
    provides: list[str],
    depends_on: list[str],
) -> str:
    data = {
        "id": role_id,
        "name": title,
        "type": role_type,
        "model": "inherit",
        "mission": mission,
        "responsibilities": responsibilities,
        "boundaries": {
            "read": ["**"],
            "write": write,
        },
        "contracts": {
            "provides": provides,
            "depends_on": depends_on,
        },
        "skills": [],
    }
    return dump_yaml(data)


def build_framework_payload(
    project: dict[str, Any],
    scan: ScanResult,
) -> dict[str, Any]:
    project_id = project["id"]
    roots = _artifact_roots(scan)
    executor = _executor_profile(scan)
    executor_write = list(executor["write"])
    executor_write.append(f".spindle/roles/executor/MEMORY.md")

    project_yaml = dump_yaml(
        {
            "spindle_version": 1,
            "id": project_id,
            "name": project["name"],
            "artifact_roots": roots,
        }
    )
    organization_yaml = dump_yaml(
        {
            "version": 1,
            "root": "commander",
            "roles": [
                {"id": "commander", "reports_to": None, "title": "总指挥"},
                {"id": "executor", "reports_to": "commander", "title": executor["title"]},
                {"id": "checker", "reports_to": "commander", "title": "检查角色"},
            ],
        }
    )

    role_files = {
        "commander": _role_yaml(
            "commander",
            "总指挥",
            "commander",
            "分析需求、组织任务、复核验收并汇总给人。",
            [
                "把人的需求拆成可验收的任务",
                "按组织关系指派任务并安排检查",
                "在失败或驳回时先复盘任务、指派、支持与组织",
                "审核经验候选并决定写入去向",
            ],
            [],
            ["组织决策、任务分派与验收汇总"],
            ["人的需求与项目目标"],
        ),
        "executor": _role_yaml(
            "executor",
            executor["title"],
            "executor",
            executor["mission"],
            executor["responsibilities"],
            executor_write,
            executor["provides"],
            ["总指挥下发的任务与验收标准"],
        ),
        "checker": _role_yaml(
            "checker",
            "检查角色",
            "checker",
            "按验收标准独立检查交付物，给出可追溯的结论。",
            [
                "核对验收标准与工件内容",
                "记录通过项、不通过项与改进建议",
                "不修改执行角色的工件",
            ],
            [],
            ["验收结论与问题清单"],
            ["执行角色提交的工件与验收标准"],
        ),
    }

    files: list[dict[str, str]] = [
        {"path": ".spindle/project.yaml", "content": project_yaml},
        {"path": ".spindle/organization.yaml", "content": organization_yaml},
        {"path": ".spindle/lessons.md", "content": LESSONS_TEMPLATE},
    ]
    for role_id, content in role_files.items():
        files.append({"path": f".spindle/roles/{role_id}/role.yaml", "content": content})
        files.append(
            {
                "path": f".spindle/roles/{role_id}/MEMORY.md",
                "content": MEMORY_TEMPLATE,
            }
        )

    kind_label = {"software": "软件", "docs": "文档", "generic": "通用"}[scan.kind]
    rationale = (
        f"M0 确定性模板根据扫描结果（{kind_label}项目）生成最小组织："
        "总指挥作为根，执行角色负责工件，检查角色独立验收。"
        f" 扫描摘要：{scan.summary}"
    )
    return {
        "rationale": rationale,
        "scan": scan.to_dict(),
        "artifact_roots": roots,
        "gitignore_entry": ".spindle/runtime/",
        "files": files,
    }
