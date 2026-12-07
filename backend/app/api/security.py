"""本机访问安全：Origin/Host 白名单校验。

服务只监听 127.0.0.1，但没有 token，所以跨站请求是唯一的外部入口风险：
恶意网页可以替用户调用本机 API。校验 Origin 与 Host 是否指向本机即可拦截。
"""

from __future__ import annotations

from urllib.parse import urlsplit

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _host_of(value: str) -> str:
    """从 Host 头或 Origin 里取出主机名，去掉端口。"""
    if "://" in value:
        return (urlsplit(value).hostname or "").lower()
    return value.rsplit(":", 1)[0].strip("[]").lower() if ":" in value else value.lower()


def is_local_host(host_header: str | None) -> bool:
    """Host 必须是本机名，防 DNS rebinding。"""
    if not host_header:
        return False
    return _host_of(host_header) in LOCAL_HOSTS


def is_allowed_origin(origin: str | None) -> bool:
    """缺少 Origin 的请求（curl、同源导航）放行；有则必须指向本机。"""
    if not origin or origin == "null":
        return origin is None
    return _host_of(origin) in LOCAL_HOSTS
