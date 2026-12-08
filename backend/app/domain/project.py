"""项目登记：projects.yaml 的读写、ID 生成与路径校验。"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from pathlib import Path

import yaml

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class ProjectError(ValueError):
    """项目登记相关的用户可见错误，消息直接返回给前端。"""


@dataclass(frozen=True)
class Project:
    """一条项目登记记录。managed 为真表示项目目录在工作区内。"""

    id: str
    name: str
    path: str
    managed: bool
    # 旧登记没有该字段，读取时留空；前端排序把空值排最后。
    created_at: str = ""

    def resolve(self, home: Path) -> Path:
        """把登记里的路径还原成绝对路径；托管项目相对工作区解析。"""
        return home / self.path if self.managed else Path(self.path)


def normalize_path(path: Path) -> str:
    """真实路径 + 大小写不敏感的归一化键，用于判重。

    符号链接必须先解析再比较，否则同一目录可通过不同链接重复登记。
    """
    resolved = path.expanduser().resolve()
    return str(resolved).lower()


def make_slug(name: str, existing: set[str]) -> str:
    """从项目名生成 ASCII slug；纯中文或已占用时回退到随机后缀。"""
    ascii_part = re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-_")
    candidate = ascii_part[:48] or f"project-{secrets.token_hex(4)}"
    if candidate in existing:
        candidate = f"{candidate}-{secrets.token_hex(2)}"
    return candidate


def validate_slug(slug: str) -> str:
    if not SLUG_RE.match(slug):
        raise ProjectError("项目 ID 只能用小写字母、数字、下划线和连字符，且需以字母或数字开头")
    return slug


def load_registry(path: Path) -> list[Project]:
    """读 projects.yaml；文件不存在时返回空表。"""
    if not path.exists():
        return []
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    items = raw.get("projects") or []
    return [
        Project(
            id=str(item["id"]),
            name=str(item.get("name") or item["id"]),
            path=str(item["path"]),
            managed=bool(item.get("managed", True)),
            created_at=str(item.get("created_at") or ""),
        )
        for item in items
    ]


def save_registry(path: Path, projects: list[Project]) -> None:
    """整表重写；登记表很小，不需要增量合并。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "projects": [
            {
                "id": p.id,
                "name": p.name,
                "path": p.path,
                "managed": p.managed,
                "created_at": p.created_at,
            }
            for p in projects
        ]
    }
    path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def find_by_path(projects: list[Project], home: Path, target: Path) -> Project | None:
    """同一真实路径重复接入时复用已有记录，不再登记第二条。"""
    key = normalize_path(target)
    for project in projects:
        if normalize_path(project.resolve(home)) == key:
            return project
    return None


def find_by_id(projects: list[Project], project_id: str) -> Project | None:
    return next((p for p in projects if p.id == project_id), None)
