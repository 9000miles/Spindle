"""项目服务：登记、接入、重新定位与框架状态检查。

只做编排层允许的确定性工作：读写 projects.yaml、校验路径、判断 .spindle 状态。
不调用模型，不生成组织内容。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from app.bootstrap.schema import FRAMEWORK_MISSING, check_framework
from app.core.clock import now_iso
from app.core.config import Settings
from app.domain.project import (
    Project,
    ProjectError,
    find_by_id,
    find_by_path,
    load_registry,
    make_slug,
    save_registry,
    validate_slug,
)


@dataclass(frozen=True)
class ProjectView:
    """项目列表用的聚合视图，含框架状态与路径可用性。"""

    id: str
    name: str
    path: str
    managed: bool
    available: bool
    framework: str
    created_at: str = ""


def framework_status(project_dir: Path) -> str:
    """判断 .spindle 状态；校验规则全部来自 bootstrap 层，这里只转发结果。"""
    status, _ = check_framework(project_dir)
    return status


class ProjectService:
    """项目登记的唯一入口。所有写操作都经由这里，避免分散改 projects.yaml。"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _load(self) -> list[Project]:
        return load_registry(self._settings.projects_file)

    def _save(self, projects: list[Project]) -> None:
        save_registry(self._settings.projects_file, projects)

    def list(self) -> list[ProjectView]:
        projects = self._load()
        views: list[ProjectView] = []
        for project in projects:
            directory = project.resolve(self._settings.home)
            views.append(
                ProjectView(
                    id=project.id,
                    name=project.name,
                    path=str(directory),
                    managed=project.managed,
                    available=directory.is_dir(),
                    framework=framework_status(directory) if directory.is_dir() else FRAMEWORK_MISSING,
                    created_at=project.created_at,
                )
            )
        return views

    def create(self, name: str, project_id: str | None = None) -> ProjectView:
        """新建托管项目：只建目录并登记，不预写框架、不初始化 Git。"""
        name = name.strip()
        if not name:
            raise ProjectError("项目名不能为空")

        projects = self._load()
        existing_ids = {p.id for p in projects}
        slug = validate_slug(project_id) if project_id else make_slug(name, existing_ids)
        if slug in existing_ids:
            raise ProjectError(f"项目 ID {slug} 已被占用")

        directory = self._settings.home / "projects" / slug
        if directory.exists():
            raise ProjectError(f"目录已存在：{directory}")
        directory.mkdir(parents=True)

        created_at = now_iso()
        projects.append(
            Project(id=slug, name=name, path=f"projects/{slug}", managed=True, created_at=created_at)
        )
        self._save(projects)
        return ProjectView(
            id=slug,
            name=name,
            path=str(directory),
            managed=True,
            available=True,
            framework=FRAMEWORK_MISSING,
            created_at=created_at,
        )

    def attach(self, directory: Path, name: str | None = None) -> ProjectView:
        """接入现有目录：保持原位，只登记；同一真实路径复用已有记录。"""
        directory = directory.expanduser().resolve()
        if not directory.is_dir():
            raise ProjectError(f"目录不存在或不可读：{directory}")

        projects = self._load()
        if (existing := find_by_path(projects, self._settings.home, directory)) is not None:
            return self._view(existing)

        # 已有 .spindle/project.yaml 时以其中的 id 为准，避免重复登记后身份漂移
        declared = _read_project_id(directory)
        if declared:
            if (conflict := find_by_id(projects, declared)) is not None:
                raise ProjectError(
                    f"项目 ID {declared} 已被 {conflict.resolve(self._settings.home)} 占用"
                )
            slug = validate_slug(declared)
        else:
            slug = make_slug(name or directory.name, {p.id for p in projects})

        created_at = now_iso()
        projects.append(
            Project(
                id=slug,
                name=name or directory.name,
                path=str(directory),
                managed=False,
                created_at=created_at,
            )
        )
        self._save(projects)
        return ProjectView(
            id=slug,
            name=name or directory.name,
            path=str(directory),
            managed=False,
            available=True,
            framework=framework_status(directory),
            created_at=created_at,
        )

    def relocate(self, project_id: str, directory: Path) -> ProjectView:
        """重新定位不可用项目；新目录的 .spindle id 必须与原记录一致。"""
        projects = self._load()
        project = find_by_id(projects, project_id)
        if project is None:
            raise ProjectError(f"项目不存在：{project_id}")

        directory = directory.expanduser().resolve()
        if not directory.is_dir():
            raise ProjectError(f"目录不存在或不可读：{directory}")

        declared = _read_project_id(directory)
        if declared and declared != project.id:
            raise ProjectError(
                f"目标目录的项目 ID 是 {declared}，与登记记录 {project.id} 不一致"
            )

        updated = Project(
            id=project.id,
            name=project.name,
            path=str(directory) if not project.managed else project.path,
            managed=project.managed,
            created_at=project.created_at,
        )
        # 托管项目只允许在原工作区内移动，避免把相对路径改成绝对路径后语义漂移
        if project.managed:
            raise ProjectError("托管项目不支持重新定位；请移回原工作区或作为现有目录接入")
        projects = [updated if p.id == project_id else p for p in projects]
        self._save(projects)
        return self._view(updated)

    def get(self, project_id: str) -> ProjectView:
        project = find_by_id(self._load(), project_id)
        if project is None:
            raise ProjectError(f"项目不存在：{project_id}")
        return self._view(project)

    def resolve_dir(self, project_id: str) -> Path:
        """解析项目目录；路径不可用时明确报错，不静默返回空。"""
        project = find_by_id(self._load(), project_id)
        if project is None:
            raise ProjectError(f"项目不存在：{project_id}")
        directory = project.resolve(self._settings.home)
        if not directory.is_dir():
            raise ProjectError(f"项目路径不可用，请重新定位：{directory}")
        return directory

    def _view(self, project: Project) -> ProjectView:
        directory = project.resolve(self._settings.home)
        available = directory.is_dir()
        return ProjectView(
            id=project.id,
            name=project.name,
            path=str(directory),
            managed=project.managed,
            available=available,
            framework=framework_status(directory) if available else FRAMEWORK_MISSING,
            created_at=project.created_at,
        )


def _read_project_id(directory: Path) -> str | None:
    """读取 .spindle/project.yaml 的 id；损坏或缺失都返回 None。"""
    meta = directory / ".spindle" / "project.yaml"
    if not meta.is_file():
        return None
    try:
        import yaml

        data = yaml.safe_load(meta.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return None
    value = data.get("id")
    return str(value) if value else None
