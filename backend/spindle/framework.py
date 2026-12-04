from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .storage import read_yaml, safe_relative_path


@dataclass(slots=True)
class FrameworkResult:
    status: str
    errors: list[str] = field(default_factory=list)
    project: dict[str, Any] | None = None
    organization: dict[str, Any] | None = None
    roles: list[dict[str, Any]] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return self.status == "valid"


def _invalid(errors: list[str], project: dict[str, Any] | None = None) -> FrameworkResult:
    return FrameworkResult(status="invalid", errors=errors, project=project)


def _as_dict(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) else None


def _string_list(value: Any) -> list[str] | None:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        return None
    return value


def _validate_artifact_roots(raw: Any, errors: list[str]) -> dict[str, str]:
    if not isinstance(raw, dict) or not raw:
        errors.append("project.yaml 的 artifact_roots 必须是非空映射。")
        return {}
    roots: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not isinstance(value, str):
            errors.append("artifact_roots 的键和值都必须是字符串。")
            continue
        try:
            relative = safe_relative_path(value)
        except ValueError as exc:
            errors.append(f"artifact_roots.{key} 无效：{exc}")
            continue
        normalized = relative.as_posix()
        if not normalized or normalized.startswith(".spindle"):
            errors.append(f"artifact_roots.{key} 不能指向 .spindle。")
            continue
        roots[key] = normalized
    return roots


def _validate_boundaries(
    role_id: str,
    boundaries: Any,
    artifact_roots: dict[str, str],
    errors: list[str],
) -> None:
    if not isinstance(boundaries, dict):
        errors.append(f"角色 {role_id} 缺少 boundaries。")
        return
    read = _string_list(boundaries.get("read", []))
    write = _string_list(boundaries.get("write", []))
    if read is None:
        errors.append(f"角色 {role_id} 的 boundaries.read 必须是字符串列表。")
    if write is None:
        errors.append(f"角色 {role_id} 的 boundaries.write 必须是字符串列表。")
        return
    memory_path = f".spindle/roles/{role_id}/MEMORY.md"
    prefixes = [value.rstrip("/") for value in artifact_roots.values()]
    for raw in write:
        try:
            normalized = safe_relative_path(raw).as_posix()
        except ValueError as exc:
            errors.append(f"角色 {role_id} 的写路径无效：{exc}")
            continue
        if normalized == memory_path:
            continue
        if any(normalized == prefix or normalized.startswith(prefix + "/") for prefix in prefixes):
            continue
        errors.append(
            f"角色 {role_id} 的写路径 {raw!r} 不在 artifact_roots 内，也不是自身 MEMORY.md。"
        )


def _validate_role_file(
    role_id: str,
    role_yaml_path: Path,
    artifact_roots: dict[str, str],
    errors: list[str],
) -> dict[str, Any] | None:
    if not role_yaml_path.is_file():
        errors.append(f"角色 {role_id} 缺少 role.yaml。")
        return None
    try:
        raw = read_yaml(role_yaml_path)
    except (OSError, yaml.YAMLError) as exc:
        errors.append(f"角色 {role_id} 的 role.yaml 无法解析：{exc}")
        return None
    role = _as_dict(raw)
    if role is None:
        errors.append(f"角色 {role_id} 的 role.yaml 必须是映射。")
        return None
    if "reports_to" in role:
        errors.append(f"角色 {role_id} 的 role.yaml 不能包含 reports_to，汇报关系只写在 organization.yaml。")
    if role.get("id") != role_id:
        errors.append(f"角色 {role_id} 的 role.yaml id 不一致。")
    if not isinstance(role.get("type"), str) or not role.get("type"):
        errors.append(f"角色 {role_id} 缺少 type。")
    if not isinstance(role.get("mission"), str) or not role.get("mission"):
        errors.append(f"角色 {role_id} 缺少 mission。")
    _validate_boundaries(role_id, role.get("boundaries"), artifact_roots, errors)
    return role


def validate_framework(root: Path, expected_id: str | None = None) -> FrameworkResult:
    """Validate a project root with a .spindle directory."""
    spindle = root / ".spindle"
    if not spindle.exists():
        return FrameworkResult(status="missing")
    if not spindle.is_dir():
        return _invalid([".spindle 不是目录。"])

    errors: list[str] = []
    project_path = spindle / "project.yaml"
    if not project_path.is_file():
        return _invalid([".spindle/project.yaml 缺失。"])
    try:
        raw_project = read_yaml(project_path)
    except (OSError, yaml.YAMLError) as exc:
        return _invalid([f".spindle/project.yaml 无法解析：{exc}"])
    project = _as_dict(raw_project)
    if project is None:
        return _invalid([".spindle/project.yaml 必须是映射。"])

    if project.get("spindle_version") != 1:
        errors.append("project.yaml 的 spindle_version 必须为 1。")
    project_id = project.get("id")
    if not isinstance(project_id, str) or not project_id:
        errors.append("project.yaml 缺少 id。")
    elif expected_id and project_id != expected_id:
        errors.append(f"project.yaml 的 id {project_id!r} 与登记 ID {expected_id!r} 不一致。")
    if not isinstance(project.get("name"), str) or not project.get("name"):
        errors.append("project.yaml 缺少 name。")
    artifact_roots = _validate_artifact_roots(project.get("artifact_roots"), errors)

    organization_path = spindle / "organization.yaml"
    if not organization_path.is_file():
        errors.append(".spindle/organization.yaml 缺失。")
        return _invalid(errors, project)
    try:
        raw_org = read_yaml(organization_path)
    except (OSError, yaml.YAMLError) as exc:
        errors.append(f".spindle/organization.yaml 无法解析：{exc}")
        return _invalid(errors, project)
    organization = _as_dict(raw_org)
    if organization is None:
        errors.append(".spindle/organization.yaml 必须是映射。")
        return _invalid(errors, project)
    if organization.get("version") != 1:
        errors.append("organization.yaml 的 version 必须为 1。")

    raw_roles = organization.get("roles")
    if not isinstance(raw_roles, list) or not raw_roles:
        errors.append("organization.yaml 的 roles 必须是非空列表。")
        return _invalid(errors, project)

    role_entries: dict[str, dict[str, Any]] = {}
    for index, raw_role in enumerate(raw_roles):
        if not isinstance(raw_role, dict):
            errors.append(f"organization.yaml 的 roles[{index}] 必须是映射。")
            continue
        role_id = raw_role.get("id")
        if not isinstance(role_id, str) or not role_id:
            errors.append(f"organization.yaml 的 roles[{index}] 缺少 id。")
            continue
        if role_id in role_entries:
            errors.append(f"organization.yaml 中角色 id 重复：{role_id}。")
            continue
        role_entries[role_id] = raw_role
        if not isinstance(raw_role.get("title"), str) or not raw_role.get("title"):
            errors.append(f"角色 {role_id} 缺少 title。")
        reports_to = raw_role.get("reports_to")
        if reports_to is not None and not isinstance(reports_to, str):
            errors.append(f"角色 {role_id} 的 reports_to 必须是字符串或 null。")

    root_id = organization.get("root")
    if root_id != "commander":
        errors.append("organization.yaml 的 root 必须是 commander。")
    roots = [role_id for role_id, role in role_entries.items() if role.get("reports_to") is None]
    if roots != ["commander"]:
        errors.append("organization.yaml 必须只有 commander 一个根角色。")
    for role_id, role in role_entries.items():
        parent = role.get("reports_to")
        if parent is None:
            continue
        if not isinstance(parent, str):
            continue
        if parent not in role_entries:
            errors.append(f"角色 {role_id} 的 reports_to 指向不存在的角色 {parent!r}。")

    # Cycle detection.
    for start in role_entries:
        seen: set[str] = set()
        current: str | None = start
        while current is not None:
            if current in seen:
                errors.append(f"organization.yaml 存在汇报环：{start}。")
                break
            seen.add(current)
            parent = role_entries.get(current, {}).get("reports_to")
            current = parent if isinstance(parent, str) else None

    roles: list[dict[str, Any]] = []
    for role_id, entry in role_entries.items():
        role = _validate_role_file(
            role_id,
            spindle / "roles" / role_id / "role.yaml",
            artifact_roots,
            errors,
        )
        if role:
            roles.append(
                {
                    "id": role_id,
                    "title": entry.get("title"),
                    "reports_to": entry.get("reports_to"),
                    "type": role.get("type"),
                    "name": role.get("name", role_id),
                    "mission": role.get("mission"),
                    "boundaries": role.get("boundaries", {}),
                }
            )

    status = "valid" if not errors else "invalid"
    return FrameworkResult(
        status=status,
        errors=errors,
        project=project if project_id else None,
        organization=organization,
        roles=roles,
    )
