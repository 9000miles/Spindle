from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path


def _default_workspace() -> Path:
    raw = os.environ.get("SPINDLE_HOME")
    if raw:
        return Path(raw).expanduser().resolve()
    repository = Path(__file__).resolve().parents[2]
    if (repository / "backend").is_dir() and (repository / "frontend").is_dir():
        return (repository / "workspace").resolve()
    return (Path.cwd() / "workspace").resolve()


@dataclass(slots=True)
class Settings:
    """Runtime configuration for one Spindle server process."""

    workspace: Path = field(default_factory=_default_workspace)
    token: str = field(
        default_factory=lambda: os.environ.get("SPINDLE_TOKEN")
        or secrets.token_urlsafe(32)
    )
    cookie_name: str = "spindle_token"
    allowed_hosts: tuple[str, ...] = (
        "127.0.0.1",
        "localhost",
        "::1",
        "testserver",
    )
    allowed_origins: tuple[str, ...] = (
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    )

    @property
    def projects_dir(self) -> Path:
        return self.workspace / "projects"

    @property
    def tmp_dir(self) -> Path:
        return self.workspace / "tmp"

    @property
    def db_path(self) -> Path:
        return self.workspace / "spindle.db"

    @property
    def registry_path(self) -> Path:
        return self.workspace / "projects.yaml"

    def ensure_dirs(self) -> None:
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
