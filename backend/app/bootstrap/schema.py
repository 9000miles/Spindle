"""框架文件校验：`.spindle/` 的结构、组织树与角色定义。

校验是框架状态的唯一判定依据：通过即 valid，缺失即 missing，其余一律 invalid。
这里只读不写，也不产生任何组织内容。
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

FRAMEWORK_MISSING = "missing"
FRAMEWORK_VALID = "valid"
FRAMEWORK_INVALID = "invalid"

SPINDLE_DIR = ".spindle"
PROJECT_FILE = "project.yaml"
ORGANIZATION_FILE = "organization.yaml"
ROLES_DIR = "roles"
MEMORY_FILE = "MEMORY.md"

# 角色定义里出现这些键说明组织关系写错了地方，组织树只认 organization.yaml
FORBIDDEN_ROLE_KEYS = ("reports_to", "subordinates", "parent")


class FrameworkError(ValueError):
    """框架校验失败；errors 保存全部问题，便于一次性提示修复。"""

    def __init__(self, errors: list[str]) -> None:
        # 保序去重：同类问题（多个角色各缺一份文件）在展示层不该重复刷屏。
        unique = list(dict.fromkeys(errors))
        super().__init__("；".join(unique))
        self.errors = unique


@dataclass(frozen=True)
class Role:
    """一个角色的校验后视图。

    title/reports_to 来自 organization.yaml；definition 是 role.yaml 的原文，
    供运行态与角色详情取用——两处内容分属不同文件，不能混用。
    """

    id: str
    title: str
    reports_to: str | None
    definition: dict[str, Any] = field(repr=False)


@dataclass(frozen=True)
class Framework:
    """校验通过的框架快照。"""

    project: dict[str, Any]
    root: str
    roles: tuple[Role, ...]

    def role(self, role_id: str) -> Role | None:
        return next((r for r in self.roles if r.id == role_id), None)

    def descendants(self, role_id: str) -> set[str]:
        """某个角色子树内的全部 id（不含自己）；派活范围判断靠它。"""
        children: dict[str | None, list[str]] = {}
        for role in self.roles:
            children.setdefault(role.reports_to, []).append(role.id)
        found: set[str] = set()
        stack = list(children.get(role_id, []))
        while stack:
            current = stack.pop()
            if current in found:
                continue
            found.add(current)
            stack.extend(children.get(current, []))
        return found

    def superior_of(self, role_id: str) -> str | None:
        """上一级；用于失败逐级上报，根节点没有上级。"""
        role = self.role(role_id)
        return role.reports_to if role else None


def check_framework(project_dir: Path) -> tuple[str, list[str]]:
    """返回 (状态, 错误列表)。调用方据此决定是否进入 bootstrap。"""
    spindle_dir = project_dir / SPINDLE_DIR
    if not spindle_dir.is_dir():
        return FRAMEWORK_MISSING, []
    try:
        load_framework(project_dir)
    except FrameworkError as exc:
        return FRAMEWORK_INVALID, exc.errors
    return FRAMEWORK_VALID, []


def load_framework(project_dir: Path) -> Framework:
    """读取并校验框架；任何一处不合法都抛 FrameworkError。"""
    spindle_dir = project_dir / SPINDLE_DIR
    if not spindle_dir.is_dir():
        raise FrameworkError([f"缺少 {SPINDLE_DIR}/ 目录"])

    errors: list[str] = []
    project = _read_yaml(spindle_dir / PROJECT_FILE, errors, required=True)
    organization = _read_yaml(spindle_dir / ORGANIZATION_FILE, errors, required=True)
    if project is None or organization is None:
        raise FrameworkError(errors)

    _validate_project(project, errors)
    roles = _validate_organization(organization, errors)
    definitions = _validate_role_files(spindle_dir, roles, errors)

    if errors:
        raise FrameworkError(errors)
    root = str(organization["root"])
    # role.yaml 才是角色定义的真相源；organization.yaml 只管汇报关系
    resolved = tuple(
        replace(role, definition=definitions.get(role.id, role.definition)) for role in roles
    )
    return Framework(project=project, root=root, roles=resolved)

def _read_yaml(
    path: Path, errors: list[str], *, required: bool, label: str | None = None
) -> dict[str, Any] | None:
    """读 YAML；文件缺失时按 required 记录错误或直接返回 None。

    label 给错误带上角色身份（如 roles/qa/role.yaml），避免多个角色报出一模一样的
    「缺少 role.yaml」，人无法从提示里看出该补哪个角色。
    """
    name = label or path.name
    if not path.is_file():
        if required:
            errors.append(f"缺少 {name}")
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        errors.append(f"{name} 无法解析：{exc}")
        return None
    if not isinstance(data, dict):
        errors.append(f"{name} 必须是映射结构")
        return None
    return data


def _validate_project(project: dict[str, Any], errors: list[str]) -> None:
    for key in ("spindle_version", "id", "name"):
        if not project.get(key):
            errors.append(f"project.yaml 缺少字段 {key}")
    version = project.get("spindle_version")
    if version is not None and version != 1:
        errors.append(f"project.yaml 的 spindle_version={version} 不受支持，当前只支持 1")


def _validate_organization(
    organization: dict[str, Any], errors: list[str]
) -> list[Role]:
    """校验组织树：唯一根、引用存在、无环、全员列全。"""
    raw_roles = organization.get("roles")
    if not isinstance(raw_roles, list) or not raw_roles:
        errors.append("organization.yaml 的 roles 必须是非空列表")
        return []

    roles: list[Role] = []
    seen: set[str] = set()
    for index, item in enumerate(raw_roles):
        if not isinstance(item, dict) or not item.get("id"):
            errors.append(f"organization.yaml 第 {index + 1} 个角色缺少 id")
            continue
        role_id = str(item["id"])
        if role_id in seen:
            errors.append(f"organization.yaml 中角色 {role_id} 重复")
            continue
        seen.add(role_id)
        reports_to = item.get("reports_to")
        roles.append(
            Role(
                id=role_id,
                title=str(item.get("title") or role_id),
                reports_to=str(reports_to) if reports_to else None,
                definition=item,
            )
        )

    roots = [role.id for role in roles if role.reports_to is None]
    if len(roots) != 1:
        errors.append(f"organization.yaml 必须且只能有一个根，当前有 {len(roots)} 个")
    elif roots[0] != organization.get("root"):
        errors.append(
            f"organization.yaml 的 root 是 {organization.get('root')}，但无上级的角色是 {roots[0]}"
        )

    for role in roles:
        if role.reports_to and role.reports_to not in seen:
            errors.append(f"角色 {role.id} 的上级 {role.reports_to} 不在角色列表中")
    # 环检测独立跑：根数量异常时也要报出环，否则修复者只看到表象
    errors.extend(_find_cycles(roles))
    return roles


def _find_cycles(roles: list[Role]) -> list[str]:
    """沿上级链回溯；走回已访问节点即存在环。"""
    parents = {role.id: role.reports_to for role in roles}
    problems: list[str] = []
    for start in parents:
        path: list[str] = []
        current: str | None = start
        while current:
            if current in path:
                problems.append(f"组织关系存在环：{' -> '.join([*path, current])}")
                break
            path.append(current)
            current = parents.get(current)
    return problems


def _validate_role_files(
    spindle_dir: Path, roles: list[Role], errors: list[str]
) -> dict[str, dict[str, Any]]:
    """每个角色必须有 role.yaml，且三处 id 一致、写边界合法。

    返回 角色 id → role.yaml 原文，供调用方替换掉 organization.yaml 里的占位定义。
    """
    roles_dir = spindle_dir / ROLES_DIR
    listed = {role.id for role in roles}
    definitions: dict[str, dict[str, Any]] = {}

    if roles_dir.is_dir():
        for child in sorted(roles_dir.iterdir()):
            if child.is_dir() and child.name not in listed:
                errors.append(f"roles/{child.name} 未在 organization.yaml 中登记")

    for role in roles:
        path = roles_dir / role.id / "role.yaml"
        definition = _read_yaml(path, errors, required=True, label=f"roles/{role.id}/role.yaml")
        if definition is None:
            continue
        definitions[role.id] = definition
        declared = definition.get("id")
        if declared != role.id:
            errors.append(
                f"roles/{role.id}/role.yaml 的 id 是 {declared}，与目录名或组织登记不一致"
            )
        for key in FORBIDDEN_ROLE_KEYS:
            if key in definition:
                errors.append(
                    f"roles/{role.id}/role.yaml 不应包含 {key}，组织关系只在 organization.yaml"
                )
        errors.extend(_validate_boundaries(role.id, definition.get("boundaries")))
    return definitions


def _validate_boundaries(role_id: str, boundaries: Any) -> list[str]:
    """写边界必须是项目内相对路径，且 .spindle/ 下只能写自己的 MEMORY.md。"""
    if not isinstance(boundaries, dict):
        return [f"角色 {role_id} 缺少 boundaries"]

    writes = boundaries.get("write")
    if not isinstance(writes, list):
        return [f"角色 {role_id} 的 boundaries.write 必须是列表"]

    problems: list[str] = []
    memory = f"{SPINDLE_DIR}/{ROLES_DIR}/{role_id}/{MEMORY_FILE}"
    for entry in writes:
        if not isinstance(entry, str) or not entry.strip():
            problems.append(f"角色 {role_id} 的写边界含非法条目")
            continue
        path = PurePosixPath(entry.replace("\\", "/"))
        if path.is_absolute() or ".." in path.parts:
            problems.append(f"角色 {role_id} 的写边界 {entry} 越出项目目录")
            continue
        if path.parts and path.parts[0] == SPINDLE_DIR and str(path) != memory:
            problems.append(
                f"角色 {role_id} 只能写 {memory}，不能写 {entry}"
            )
    return problems
