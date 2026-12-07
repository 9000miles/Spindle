"""运行配置：工作区位置、监听地址与目录约定。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _default_home() -> Path:
    """默认工作区是仓库根下的 workspace/，可用 SPINDLE_HOME 覆盖。"""
    override = os.environ.get("SPINDLE_HOME")
    if override:
        return Path(override).expanduser().resolve()
    return (Path(__file__).resolve().parents[3] / "workspace").resolve()


@dataclass(frozen=True)
class Settings:
    """进程级配置，全部由环境变量推导。"""

    home: Path
    host: str = "127.0.0.1"
    port: int = 8765

    @property
    def projects_file(self) -> Path:
        return self.home / "projects.yaml"

    @property
    def state_db(self) -> Path:
        return self.home / "state.db"

    @property
    def audit_log(self) -> Path:
        return self.home / "audit.log"

    def ensure_home(self) -> None:
        """工作区目录必须先存在，否则后续所有读写都会失败。"""
        self.home.mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    return Settings(
        home=_default_home(),
        host=os.environ.get("SPINDLE_HOST", "127.0.0.1"),
        port=int(os.environ.get("SPINDLE_PORT", "8765")),
    )
