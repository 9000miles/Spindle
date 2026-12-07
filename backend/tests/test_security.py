"""本机访问校验：Host 与 Origin 白名单。"""

from __future__ import annotations

import pytest

from app.api.security import is_allowed_origin, is_local_host


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1:8765", "localhost:5173", "127.0.0.1", "localhost", "[::1]:8765"],
)
def test_local_host_accepted(host: str) -> None:
    assert is_local_host(host)


@pytest.mark.parametrize("host", [None, "", "evil.com", "evil.com:8765", "10.0.0.5:80"])
def test_remote_host_rejected(host: str | None) -> None:
    assert not is_local_host(host)


@pytest.mark.parametrize(
    "origin",
    ["http://127.0.0.1:5173", "http://localhost:8765", "https://127.0.0.1"],
)
def test_local_origin_accepted(origin: str) -> None:
    assert is_allowed_origin(origin)


@pytest.mark.parametrize(
    "origin", ["http://evil.com", "https://evil.com:443", "null", ""]
)
def test_remote_origin_rejected(origin: str) -> None:
    assert not is_allowed_origin(origin)


def test_missing_origin_allowed() -> None:
    # curl 与同源导航不带 Origin，放行；浏览器跨站请求一定会带
    assert is_allowed_origin(None)
