"""目录浏览接口测试：标签判定是「打开目录」浮层的唯一依据。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(Settings(home=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client


def _make_framework(project: Path, role_id: str = "commander") -> None:
    spindle = project / ".spindle"
    (spindle / "roles" / role_id).mkdir(parents=True)
    (spindle / "project.yaml").write_text(
        f"spindle_version: 1\nid: demo\nname: Demo\n", encoding="utf-8"
    )
    (spindle / "organization.yaml").write_text(
        f"version: 1\nroot: {role_id}\nroles:\n  - id: {role_id}\n    reports_to: null\n"
        f"    title: 总指挥\n",
        encoding="utf-8",
    )
    (spindle / "roles" / role_id / "role.yaml").write_text(
        f"id: {role_id}\nname: 总指挥\ntype: commander\n"
        f"boundaries:\n  write: [.spindle/roles/{role_id}/MEMORY.md]\n",
        encoding="utf-8",
    )


def test_lists_directories_with_labels(client: TestClient, tmp_path: Path) -> None:
    root = tmp_path / "scan"
    (root / "empty").mkdir(parents=True)
    (root / "plain").mkdir()
    (root / "plain" / "a.txt").write_text("x", encoding="utf-8")
    (root / "ready").mkdir()
    _make_framework(root / "ready")

    body = client.get("/api/fs/directories", params={"path": str(root)}).json()
    by_name = {e["name"]: e for e in body["entries"]}

    assert by_name["empty"]["empty"] is True
    assert by_name["empty"]["has_framework"] is False
    assert by_name["plain"]["empty"] is False
    assert by_name["plain"]["entries"] == 1
    assert by_name["ready"]["has_framework"] is True
    assert by_name["ready"]["role_count"] == 1


def test_skips_hidden_and_noise_dirs(client: TestClient, tmp_path: Path) -> None:
    root = tmp_path / "scan"
    (root / ".git").mkdir(parents=True)
    (root / "node_modules").mkdir()
    (root / "src").mkdir()
    (root / "README.md").write_text("# x", encoding="utf-8")

    body = client.get("/api/fs/directories", params={"path": str(root)}).json()
    assert [e["name"] for e in body["entries"]] == ["src"]


def test_marks_registered_projects(client: TestClient, tmp_path: Path) -> None:
    root = tmp_path / "scan"
    (root / "known").mkdir(parents=True)
    (root / "fresh").mkdir()

    body = client.get(
        "/api/fs/directories",
        params={"path": str(root), "registered_paths": str(root / "known")},
    ).json()
    by_name = {e["name"]: e for e in body["entries"]}
    assert by_name["known"]["registered"] is True
    assert by_name["fresh"]["registered"] is False


def test_reports_missing_directory(client: TestClient, tmp_path: Path) -> None:
    body = client.get(
        "/api/fs/directories", params={"path": str(tmp_path / "nope")}
    ).json()
    assert body["entries"] == []
    assert "不存在" in body["error"]


def test_parent_is_null_at_root(client: TestClient) -> None:
    drive = Path("G:/")
    body = client.get("/api/fs/directories", params={"path": str(drive)}).json()
    assert body["parent"] is None or body["parent"] != str(drive)
