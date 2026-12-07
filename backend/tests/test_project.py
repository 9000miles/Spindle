"""项目登记：ID 生成、判重与路径校验。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domain.project import (
    Project,
    ProjectError,
    find_by_path,
    load_registry,
    make_slug,
    save_registry,
    validate_slug,
)


def test_make_slug_from_ascii_name() -> None:
    assert make_slug("Product Doc", set()) == "product-doc"


def test_make_slug_falls_back_for_pure_chinese() -> None:
    slug = make_slug("产品说明", set())
    assert slug.startswith("project-")
    assert validate_slug(slug)


def test_make_slug_avoids_collision() -> None:
    slug = make_slug("demo", {"demo"})
    assert slug != "demo"
    assert slug.startswith("demo-")


@pytest.mark.parametrize("bad", ["", "Demo", "a b", "-x", "项目"])
def test_validate_slug_rejects_bad(bad: str) -> None:
    with pytest.raises(ProjectError):
        validate_slug(bad)


def test_registry_roundtrip(tmp_path: Path) -> None:
    registry = tmp_path / "projects.yaml"
    projects = [
        Project(id="demo", name="产品说明", path="projects/demo", managed=True),
        Project(id="legacy", name="旧系统", path="D:/work/legacy", managed=False),
    ]
    save_registry(registry, projects)
    assert load_registry(registry) == projects


def test_load_registry_missing_file(tmp_path: Path) -> None:
    assert load_registry(tmp_path / "nope.yaml") == []


def test_find_by_path_is_case_insensitive(tmp_path: Path) -> None:
    home = tmp_path / "ws"
    project_dir = home / "projects" / "demo"
    project_dir.mkdir(parents=True)
    projects = [Project(id="demo", name="demo", path="projects/demo", managed=True)]

    assert find_by_path(projects, home, project_dir) is not None
    # 同一路径换一种大小写写法也必须命中，Windows 下是同一目录
    assert find_by_path(projects, home, Path(str(project_dir).upper())) is not None
    assert find_by_path(projects, home, home / "projects" / "other") is None
