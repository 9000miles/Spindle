"""写路径锁测试：同路径互斥、异路径并行、排序防死锁、过期自动清理。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.storage.locks import LockError, LockTimeout, PathLocks


def _locks(tmp_path: Path) -> PathLocks:
    return PathLocks(tmp_path / "state.db")


def test_acquire_and_release(tmp_path: Path) -> None:
    locks = _locks(tmp_path)
    assert locks.acquire(project_id="p1", paths=["docs/a.md"], run_id="r1") == ["docs/a.md"]
    assert locks.release("r1") == 1
    assert locks.held("p1") == []


def test_conflicting_path_is_rejected(tmp_path: Path) -> None:
    """两个运行写同一路径必须排队，不能同时进去。"""
    locks = _locks(tmp_path)
    locks.acquire(project_id="p1", paths=["docs/a.md"], run_id="r1")
    with pytest.raises(LockTimeout):
        locks.acquire(project_id="p1", paths=["docs/a.md"], run_id="r2")


def test_different_paths_run_in_parallel(tmp_path: Path) -> None:
    """异角色并行：路径不重叠就都该拿到锁。"""
    locks = _locks(tmp_path)
    locks.acquire(project_id="p1", paths=["docs/**"], run_id="r1")
    locks.acquire(project_id="p1", paths=["src/**"], run_id="r2")
    assert len(locks.held("p1")) == 2


def test_partial_conflict_rolls_back(tmp_path: Path) -> None:
    """一次要多个路径时要么全拿到，要么一个都不留。"""
    locks = _locks(tmp_path)
    locks.acquire(project_id="p1", paths=["docs/a.md"], run_id="r1")
    with pytest.raises(LockTimeout):
        locks.acquire(project_id="p1", paths=["docs/a.md", "src/b.py"], run_id="r2")
    assert [item["path"] for item in locks.held("p1")] == ["docs/a.md"]


def test_same_run_is_reentrant(tmp_path: Path) -> None:
    """同一运行重复申请自己的锁不该自己把自己挡住。"""
    locks = _locks(tmp_path)
    locks.acquire(project_id="p1", paths=["docs/a.md"], run_id="r1")
    locks.acquire(project_id="p1", paths=["docs/a.md"], run_id="r1")
    assert locks.release("r1") == 1


def test_paths_are_sorted_and_normalized(tmp_path: Path) -> None:
    """排序防死锁，正斜杠小写让 Windows 上两种写法抢同一把锁。"""
    locks = _locks(tmp_path)
    acquired = locks.acquire(
        project_id="p1", paths=["SRC\\B.py", "docs/A.md", "src\\b.py"], run_id="r1"
    )
    assert acquired == ["docs/a.md", "src/b.py"]


def test_escape_paths_are_rejected(tmp_path: Path) -> None:
    locks = _locks(tmp_path)
    for bad in ("/etc/passwd", "../outside", ""):
        with pytest.raises(LockError):
            locks.acquire(project_id="p1", paths=[bad], run_id="r1")


def test_expired_lock_is_reclaimed(tmp_path: Path) -> None:
    """进程崩了留下的锁不能永久挡住别人，过期就该被清理。"""
    locks = _locks(tmp_path)
    locks.acquire(project_id="p1", paths=["docs/a.md"], run_id="r1", ttl_seconds=-1)
    locks.acquire(project_id="p1", paths=["docs/a.md"], run_id="r2")
    assert [item["run_id"] for item in locks.held("p1")] == ["r2"]


def test_renew_extends_lock(tmp_path: Path) -> None:
    locks = _locks(tmp_path)
    locks.acquire(project_id="p1", paths=["docs/a.md"], run_id="r1", ttl_seconds=-1)
    locks.renew("r1", ttl_seconds=600)
    with pytest.raises(LockTimeout):
        locks.acquire(project_id="p1", paths=["docs/a.md"], run_id="r2")


def test_same_path_in_different_projects_is_independent(tmp_path: Path) -> None:
    """不同项目里的同名路径互不干扰：锁的作用域是项目内路径。"""
    locks = _locks(tmp_path)
    locks.acquire(project_id="p1", paths=["docs/a.md"], run_id="r1")
    locks.acquire(project_id="p2", paths=["docs/a.md"], run_id="r2")
    assert [item["run_id"] for item in locks.held("p1")] == ["r1"]
    assert [item["run_id"] for item in locks.held("p2")] == ["r2"]


def test_empty_paths_acquire_nothing(tmp_path: Path) -> None:
    assert _locks(tmp_path).acquire(project_id="p1", paths=[], run_id="r1") == []


def test_clear_all_drops_every_project_lock(tmp_path: Path) -> None:
    """进程重启会调用 clear_all：残留锁清干净，否则新任务被上进程的锁误挡。"""
    locks = _locks(tmp_path)
    locks.acquire(project_id="p1", paths=["docs/a.md"], run_id="r1")
    locks.acquire(project_id="p2", paths=["docs/a.md"], run_id="r2")
    locks.clear_all()
    assert locks.held("p1") == []
    assert locks.held("p2") == []
    # 清完后同一路径可以被新运行重新拿到
    locks.acquire(project_id="p1", paths=["docs/a.md"], run_id="r3")
