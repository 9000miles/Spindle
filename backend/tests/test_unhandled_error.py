"""未处理异常兜底：必须回 JSON 500，不能让前端拿到 HTML 错误页。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_unhandled_exception_returns_json(tmp_path: Path) -> None:
    app = create_app(Settings(home=tmp_path / "workspace"))

    @app.get("/api/_boom")
    def boom() -> None:
        raise RuntimeError("故意炸")

    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
        response = client.get("/api/_boom")
        assert response.status_code == 500
        body = response.json()
        assert body["code"] == "internal_error"
        assert "RuntimeError" in body["detail"]
        # 内部错误消息不进响应体
        assert "故意炸" not in response.text
