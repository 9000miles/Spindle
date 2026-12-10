"""用量快照领域逻辑与用量只读接口的针对性测试。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.domain.usage import (
    CRITICAL_PCT,
    WARNING_PCT,
    build_snapshot,
    history_points,
    usage_level,
)
from app.main import create_app
from app.models.usage import TokenUsage, UsageTags, record_usage


def _entry(in_: int, out: int, **extra: object) -> dict[str, object]:
    return {"token_in": in_, "token_out": out, **extra}


def test_usage_level_thresholds() -> None:
    """占用率分档边界：未到 warning 是绿，到线变黄，到 critical 变红。"""
    assert usage_level(WARNING_PCT - 0.1) == "normal"
    assert usage_level(WARNING_PCT) == "warning"
    assert usage_level(CRITICAL_PCT - 0.1) == "warning"
    assert usage_level(CRITICAL_PCT) == "critical"


def test_build_snapshot_aggregates_and_groups() -> None:
    """四元组求和、按角色/会话分组；cache 是 token_in 子集，不重复计入 total。"""
    snapshot = build_snapshot(
        [
            _entry(100, 20, cache_read_tokens=40, role_id="dev", session_id="s1"),
            _entry(50, 10, cache_write_tokens=5, role_id="qa", session_id="s1"),
            _entry(30, 5, role_id="dev", session_id="s2"),
        ],
        window_limit=1000,
        captured_at="t",
    )
    assert snapshot.token_in == 180
    assert snapshot.token_out == 35
    assert snapshot.total == 215
    assert snapshot.cache_read_tokens == 40
    assert snapshot.cache_write_tokens == 5
    assert snapshot.by_role == {"dev": 155, "qa": 60}
    assert snapshot.by_session == {"s1": 180, "s2": 35}
    assert snapshot.utilization_pct == 21.5
    assert snapshot.level == "normal"
    assert snapshot.captured_at == "t"


def test_build_snapshot_critical_and_zero_window() -> None:
    """占用率到红线变色；窗口上限非法时不除零、占用率按 0。"""
    hot = build_snapshot([_entry(95, 0)], window_limit=100)
    assert hot.utilization_pct == 95.0
    assert hot.level == "critical"
    assert build_snapshot([_entry(10, 0)], window_limit=0).utilization_pct == 0.0


def test_history_points_cumulative() -> None:
    """时间序列每条给当次增量与累计值，顺序与入参一致。"""
    points = history_points([_entry(10, 2), _entry(20, 3)])
    assert [point["cumulative"] for point in points] == [12, 35]
    assert points[1]["total"] == 23


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    """临时工作区；lifespan 会把用量账本指向该库，写读同源互不污染。"""
    app = create_app(Settings(home=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client


def test_usage_api_reports_recorded_tokens(client: TestClient) -> None:
    """发消息落库后，快照接口读到的分项与 events 表一致；按会话过滤生效。"""
    client.post("/api/projects", json={"name": "demo"})
    record_usage(
        TokenUsage(token_in=100, token_out=25, cache_read_tokens=40),
        UsageTags(project_id="demo", session_id="s1", role_id="dev"),
        model="test-model",
    )
    record_usage(
        TokenUsage(token_in=200, token_out=50),
        UsageTags(project_id="demo", session_id="s2"),
    )

    body = client.get("/api/projects/demo/usage").json()
    assert body["token_in"] == 300
    assert body["token_out"] == 75
    assert body["cache_read_tokens"] == 40
    assert body["total"] == 375
    assert body["window_limit"] > 0
    assert body["by_role"] == {"dev": 125}

    scoped = client.get("/api/projects/demo/usage", params={"session_id": "s1"}).json()
    assert scoped["token_in"] == 100
    assert scoped["by_session"] == {"s1": 125}

    history = client.get("/api/projects/demo/usage/history").json()["points"]
    assert [point["cumulative"] for point in history] == [125, 375]
