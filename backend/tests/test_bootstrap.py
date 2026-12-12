"""框架校验与原子应用测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.bootstrap.apply import FileChange, apply_changes
from app.bootstrap.diff import render_diff
from app.bootstrap.schema import (
    FRAMEWORK_INVALID,
    FRAMEWORK_MISSING,
    FRAMEWORK_VALID,
    FrameworkError,
    check_framework,
    load_framework,
)

PROJECT_YAML = """spindle_version: 1
id: demo
name: 产品说明
model: inherit
"""

ORGANIZATION_YAML = """version: 1
root: commander
roles:
  - id: commander
    reports_to: null
    title: 总指挥
  - id: writer
    reports_to: commander
    title: 文档工程师
"""

COMMANDER_ROLE = """id: commander
name: 总指挥
type: commander
boundaries:
  read: ["**"]
  write: [".spindle/roles/commander/MEMORY.md"]
"""

WRITER_ROLE = """id: writer
name: 文档工程师
type: executor
boundaries:
  read: ["**"]
  write:
    - "docs/**"
    - ".spindle/roles/writer/MEMORY.md"
"""


def _write_framework(project_dir: Path, *, organization: str = ORGANIZATION_YAML) -> None:
    spindle = project_dir / ".spindle"
    (spindle / "roles" / "commander").mkdir(parents=True)
    (spindle / "roles" / "writer").mkdir(parents=True)
    (spindle / "project.yaml").write_text(PROJECT_YAML, encoding="utf-8")
    (spindle / "organization.yaml").write_text(organization, encoding="utf-8")
    (spindle / "roles" / "commander" / "role.yaml").write_text(COMMANDER_ROLE, encoding="utf-8")
    (spindle / "roles" / "writer" / "role.yaml").write_text(WRITER_ROLE, encoding="utf-8")


def test_missing_framework(tmp_path: Path) -> None:
    assert check_framework(tmp_path) == (FRAMEWORK_MISSING, [])


def test_valid_framework(tmp_path: Path) -> None:
    _write_framework(tmp_path)
    status, errors = check_framework(tmp_path)
    assert (status, errors) == (FRAMEWORK_VALID, [])
    framework = load_framework(tmp_path)
    assert framework.root == "commander"
    assert [r.id for r in framework.roles] == ["commander", "writer"]
    assert framework.role("writer").title == "文档工程师"


def test_spindle_dir_without_project_yaml_is_invalid(tmp_path: Path) -> None:
    (tmp_path / ".spindle").mkdir()
    assert check_framework(tmp_path)[0] == FRAMEWORK_INVALID


def test_two_roots_invalid(tmp_path: Path) -> None:
    _write_framework(
        tmp_path,
        organization="""version: 1
root: commander
roles:
  - id: commander
    reports_to: null
  - id: writer
    reports_to: null
""",
    )
    status, errors = check_framework(tmp_path)
    assert status == FRAMEWORK_INVALID
    assert any("只能有一个根" in e for e in errors)


def test_root_mismatch_invalid(tmp_path: Path) -> None:
    _write_framework(
        tmp_path,
        organization="""version: 1
root: writer
roles:
  - id: commander
    reports_to: null
  - id: writer
    reports_to: commander
""",
    )
    assert any("root" in e for e in check_framework(tmp_path)[1])


def test_cycle_invalid(tmp_path: Path) -> None:
    _write_framework(
        tmp_path,
        organization="""version: 1
root: commander
roles:
  - id: commander
    reports_to: writer
  - id: writer
    reports_to: commander
""",
    )
    status, errors = check_framework(tmp_path)
    assert status == FRAMEWORK_INVALID
    assert any("环" in e for e in errors)


def test_unknown_parent_invalid(tmp_path: Path) -> None:
    _write_framework(
        tmp_path,
        organization="""version: 1
root: commander
roles:
  - id: commander
    reports_to: null
  - id: writer
    reports_to: ghost
""",
    )
    assert any("ghost" in e for e in check_framework(tmp_path)[1])


def test_role_id_mismatch_invalid(tmp_path: Path) -> None:
    _write_framework(tmp_path)
    (tmp_path / ".spindle" / "roles" / "writer" / "role.yaml").write_text(
        WRITER_ROLE.replace("id: writer", "id: author"), encoding="utf-8"
    )
    status, errors = check_framework(tmp_path)
    assert status == FRAMEWORK_INVALID
    assert any("不一致" in e for e in errors)


def test_unlisted_role_directory_invalid(tmp_path: Path) -> None:
    _write_framework(tmp_path)
    (tmp_path / ".spindle" / "roles" / "ghost").mkdir()
    assert any("未在 organization.yaml" in e for e in check_framework(tmp_path)[1])


def test_multiple_missing_role_files_report_distinct_and_unique(tmp_path: Path) -> None:
    """多个角色缺 role.yaml 时，错误要各带角色身份且保序去重，不刷屏重复文案。"""
    _write_framework(tmp_path)
    for role_id in ("commander", "writer"):
        (tmp_path / ".spindle" / "roles" / role_id / "role.yaml").unlink()
    status, errors = check_framework(tmp_path)
    assert status == FRAMEWORK_INVALID
    assert "缺少 roles/commander/role.yaml" in errors
    assert "缺少 roles/writer/role.yaml" in errors
    # 同类问题只按角色区分，不该出现两条一模一样的「缺少 role.yaml」。
    assert len(errors) == len(set(errors))
    assert sum("缺少" in e and "role.yaml" in e for e in errors) == 2


def test_reports_to_inside_role_file_invalid(tmp_path: Path) -> None:
    _write_framework(tmp_path)
    path = tmp_path / ".spindle" / "roles" / "writer" / "role.yaml"
    path.write_text(WRITER_ROLE + "reports_to: commander\n", encoding="utf-8")
    assert any("organization.yaml" in e for e in check_framework(tmp_path)[1])


@pytest.mark.parametrize(
    "write_entry",
    ['"../outside/**"', '"/etc/**"', '".spindle/lessons.md"', '".spindle/roles/other/MEMORY.md"'],
)
def test_illegal_write_boundary_invalid(tmp_path: Path, write_entry: str) -> None:
    _write_framework(tmp_path)
    role = f"""id: writer
name: 文档工程师
boundaries:
  write: [{write_entry}]
"""
    (tmp_path / ".spindle" / "roles" / "writer" / "role.yaml").write_text(role, encoding="utf-8")
    assert check_framework(tmp_path)[0] == FRAMEWORK_INVALID


def test_unsupported_version_invalid(tmp_path: Path) -> None:
    _write_framework(tmp_path)
    (tmp_path / ".spindle" / "project.yaml").write_text(
        PROJECT_YAML.replace("spindle_version: 1", "spindle_version: 9"), encoding="utf-8"
    )
    assert any("spindle_version" in e for e in check_framework(tmp_path)[1])


def test_apply_creates_framework(tmp_path: Path) -> None:
    changes = [
        FileChange(".spindle/project.yaml", PROJECT_YAML),
        FileChange(".spindle/organization.yaml", ORGANIZATION_YAML),
        FileChange(".spindle/roles/commander/role.yaml", COMMANDER_ROLE),
        FileChange(".spindle/roles/writer/role.yaml", WRITER_ROLE),
    ]
    written = apply_changes(tmp_path, changes)
    assert len(written) == 4
    assert check_framework(tmp_path)[0] == FRAMEWORK_VALID


def test_apply_rejects_non_framework_path(tmp_path: Path) -> None:
    with pytest.raises(FrameworkError):
        apply_changes(tmp_path, [FileChange("src/main.py", "print(1)")])


def test_apply_rejects_path_escape(tmp_path: Path) -> None:
    with pytest.raises(FrameworkError):
        apply_changes(tmp_path, [FileChange(".spindle/../../evil.yaml", "x")])


def test_apply_rejects_duplicate_paths(tmp_path: Path) -> None:
    with pytest.raises(FrameworkError):
        apply_changes(
            tmp_path,
            [
                FileChange(".spindle/project.yaml", PROJECT_YAML),
                FileChange(".spindle/project.yaml", PROJECT_YAML),
            ],
        )


def test_apply_rejects_invalid_result(tmp_path: Path) -> None:
    """写进去的框架不合法时必须报错，调用方据此标记提案失败。"""
    with pytest.raises(FrameworkError):
        apply_changes(
            tmp_path,
            [FileChange(".spindle/project.yaml", PROJECT_YAML)],  # 缺 organization.yaml
        )


def test_apply_backs_up_existing_framework(tmp_path: Path) -> None:
    _write_framework(tmp_path)
    apply_changes(
        tmp_path,
        [FileChange(".spindle/organization.yaml", ORGANIZATION_YAML.replace("文档工程师", "写作"))],
    )
    backups = list((tmp_path / ".spindle" / "runtime" / "backups").iterdir())
    assert len(backups) == 1
    assert (backups[0] / "organization.yaml").is_file()


def test_apply_is_idempotent(tmp_path: Path) -> None:
    changes = [
        FileChange(".spindle/project.yaml", PROJECT_YAML),
        FileChange(".spindle/organization.yaml", ORGANIZATION_YAML),
        FileChange(".spindle/roles/commander/role.yaml", COMMANDER_ROLE),
        FileChange(".spindle/roles/writer/role.yaml", WRITER_ROLE),
    ]
    apply_changes(tmp_path, changes)
    apply_changes(tmp_path, changes)
    assert check_framework(tmp_path)[0] == FRAMEWORK_VALID


def test_diff_marks_new_files(tmp_path: Path) -> None:
    diff = render_diff(tmp_path, [FileChange(".spindle/project.yaml", PROJECT_YAML)])
    assert "--- /dev/null" in diff
    assert "+id: demo" in diff


def test_diff_against_existing_file(tmp_path: Path) -> None:
    _write_framework(tmp_path)
    diff = render_diff(tmp_path, [FileChange(".spindle/project.yaml", PROJECT_YAML.replace("demo", "demo2"))])
    assert "--- .spindle/project.yaml" in diff
    assert "-id: demo" in diff
    assert "+id: demo2" in diff


def test_diff_no_newline_at_eof_marker(tmp_path: Path) -> None:
    """末尾无换行的行补标记，不与下一行/下一文件头粘连（Issue #17）。"""
    diff = render_diff(
        tmp_path,
        [
            FileChange(".spindle/project.yaml", "model: inherit"),
            FileChange(".spindle/organization.yaml", "root: commander"),
        ],
    )
    # 每个无换行末行后都应紧跟标记与换行，不能再出现粘连。
    assert "+model: inherit\n" in diff
    assert "+model: inherit\n\\ No newline at end of file\n" in diff
    assert "+root: commander\n\\ No newline at end of file\n" in diff
    assert "inherit---" not in diff
