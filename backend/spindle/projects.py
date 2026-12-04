from __future__ import annotations

import os
import shutil
import stat
import string
from pathlib import Path
from typing import Any

import yaml

from .config import Settings
from .framework import validate_framework
from .storage import (
    Database,
    Workspace,
    ensure_project_id,
    now_iso,
    read_yaml,
)


class ProjectError(ValueError):
    pass


class ProjectService:
    def __init__(self, settings: Settings, workspace: Workspace, db: Database):
        self.settings = settings
        self.workspace = workspace
        self.db = db

    def _summary(self, project: dict[str, Any]) -> dict[str, Any]:
        result = dict(project)
        try:
            root = self.workspace.project_root(project)
        except (OSError, ValueError):
            result.update(
                {
                    "path": project.get("path", ""),
                    "framework_status": "unavailable",
                    "errors": ["项目路径无法解析。"],
                }
            )
            return result
        result["path"] = str(root)
        if not root.is_dir():
            result["framework_status"] = "unavailable"
            result["errors"] = ["项目路径不存在或不可读。"]
            return result
        framework = validate_framework(root, expected_id=project["id"])
        result["framework_status"] = framework.status
        result["errors"] = framework.errors
        return result

    def list_projects(self) -> list[dict[str, Any]]:
        return [self._summary(project) for project in self.workspace.read_registry()]

    def get_project(self, project_id: str) -> dict[str, Any]:
        project = self.workspace.get_project(project_id)
        if project is None:
            raise KeyError(project_id)
        return self._summary(project)

    def get_raw_project(self, project_id: str) -> dict[str, Any]:
        project = self.workspace.get_project(project_id)
        if project is None:
            raise KeyError(project_id)
        return project

    def create_project(self, name: str, raw_id: str | None = None) -> dict[str, Any]:
        try:
            project_id = ensure_project_id(raw_id, name)
        except ValueError as exc:
            raise ProjectError(str(exc)) from exc
        if self.workspace.get_project(project_id) is not None:
            raise ProjectError(f"项目 ID 已存在：{project_id}")
        target = self.settings.projects_dir / project_id
        if target.exists():
            raise ProjectError(f"项目目录已存在：{target}")
        target.mkdir(parents=True)
        project = {
            "id": project_id,
            "name": name.strip(),
            "path": f"projects/{project_id}",
            "managed": True,
            "created_at": now_iso(),
        }
        try:
            self.workspace.add_project(project)
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            raise
        self.db.add_event(
            project_id,
            "project.created",
            {"name": project["name"], "managed": True},
        )
        return self._summary(project)

    def attach_project(self, raw_path: str, raw_id: str | None = None) -> dict[str, Any]:
        try:
            path = Path(raw_path).expanduser().resolve(strict=True)
        except (OSError, ValueError) as exc:
            raise ProjectError(f"目录不可用：{exc}") from exc
        if not path.is_dir():
            raise ProjectError("选择的是文件，不是目录。")
        existing = self.workspace.find_by_path(path)
        if existing is not None:
            if raw_id and raw_id != existing["id"]:
                raise ProjectError(f"该目录已登记为项目 {existing['id']}。")
            return self._summary(existing)

        project_yaml = path / ".spindle" / "project.yaml"
        existing_id: str | None = None
        existing_name: str | None = None
        if project_yaml.is_file():
            try:
                raw = read_yaml(project_yaml)
                if isinstance(raw, dict):
                    if isinstance(raw.get("id"), str):
                        existing_id = raw["id"]
                    if isinstance(raw.get("name"), str):
                        existing_name = raw["name"]
            except (OSError, yaml.YAMLError):
                pass

        if raw_id and existing_id and raw_id != existing_id:
            raise ProjectError(
                f"目录内的 project.yaml 使用 ID {existing_id!r}，与输入 {raw_id!r} 不一致。"
            )
        try:
            project_id = ensure_project_id(
                raw_id or existing_id or path.name,
                existing_name or path.name,
            )
        except ValueError as exc:
            raise ProjectError(str(exc)) from exc
        if self.workspace.get_project(project_id) is not None:
            raise ProjectError(f"项目 ID 已存在：{project_id}")
        project = {
            "id": project_id,
            "name": existing_name or path.name,
            "path": str(path),
            "managed": False,
            "created_at": now_iso(),
        }
        self.workspace.add_project(project)
        self.db.add_event(
            project_id,
            "project.attached",
            {"path": str(path), "managed": False},
        )
        return self._summary(project)

    def relocate_project(self, project_id: str, raw_path: str) -> dict[str, Any]:
        project = self.get_raw_project(project_id)
        try:
            path = Path(raw_path).expanduser().resolve(strict=True)
        except (OSError, ValueError) as exc:
            raise ProjectError(f"目录不可用：{exc}") from exc
        if not path.is_dir():
            raise ProjectError("选择的是文件，不是目录。")
        project_yaml = path / ".spindle" / "project.yaml"
        if project_yaml.is_file():
            try:
                raw = read_yaml(project_yaml)
                found_id = raw.get("id") if isinstance(raw, dict) else None
                if isinstance(found_id, str) and found_id != project_id:
                    raise ProjectError(
                        f"目录内项目 ID 为 {found_id!r}，与当前项目 {project_id!r} 不一致。"
                    )
            except (OSError, yaml.YAMLError) as exc:
                raise ProjectError(f"无法读取 project.yaml：{exc}") from exc
        if self.workspace.find_by_path(path) not in (None, project):
            raise ProjectError("该目录已登记为其他项目。")
        updated = self.workspace.update_project(project_id, path=str(path))
        self.db.add_event(
            project_id,
            "project.relocated",
            {"from": project.get("path"), "to": str(path)},
        )
        return self._summary(updated)

    def organization(self, project_id: str) -> dict[str, Any]:
        project = self.get_raw_project(project_id)
        root = self.workspace.project_root(project)
        if not root.is_dir():
            return {
                "status": "unavailable",
                "errors": ["项目路径不存在或不可读。"],
                "roles": [],
                "organization": None,
            }
        framework = validate_framework(root, expected_id=project_id)
        return {
            "status": framework.status,
            "errors": framework.errors,
            "roles": framework.roles,
            "organization": framework.organization,
        }


def list_directories(raw_path: str | None) -> dict[str, Any]:
    roots = _filesystem_roots()
    if not raw_path:
        current = Path.home().resolve()
        if not current.is_dir():
            current = Path(roots[0]) if roots else Path.cwd()
    else:
        try:
            current = Path(raw_path).expanduser().resolve(strict=True)
        except (OSError, ValueError) as exc:
            raise ProjectError(f"目录不可用：{exc}") from exc
        if not current.is_dir():
            raise ProjectError("选择的是文件，不是目录。")

    directories: list[dict[str, str]] = []
    try:
        with os.scandir(current) as iterator:
            entries = sorted(iterator, key=lambda entry: entry.name.lower())
    except OSError as exc:
        raise ProjectError(f"目录不可读：{exc}") from exc

    for entry in entries:
        try:
            if not entry.is_dir(follow_symlinks=False):
                continue
        except OSError:
            continue
        path = Path(entry.path)
        if _is_reparse_point(path):
            continue
        directories.append({"name": entry.name, "path": str(path)})

    parent: str | None = None
    if current.parent != current:
        parent = str(current.parent)
    return {
        "path": str(current),
        "parent": parent,
        "roots": roots,
        "directories": directories,
    }


def _filesystem_roots() -> list[str]:
    if os.name == "nt":
        roots = []
        for letter in string.ascii_uppercase:
            candidate = Path(f"{letter}:\\")
            if candidate.exists():
                roots.append(str(candidate))
        return roots
    return ["/"]


def _is_reparse_point(path: Path) -> bool:
    try:
        info = path.stat(follow_symlinks=False)
    except OSError:
        return True
    attributes = getattr(info, "st_file_attributes", 0)
    return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
