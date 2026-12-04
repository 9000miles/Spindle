from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

IGNORED_DIRS = {
    ".git",
    ".spindle",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
    "target",
    "out",
    "coverage",
    ".next",
    ".nuxt",
}
IGNORED_FILES = {".env", ".env.local", ".DS_Store", "Thumbs.db"}
BINARY_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".pdf",
    ".zip",
    ".gz",
    ".7z",
    ".rar",
    ".mp3",
    ".mp4",
    ".mov",
    ".avi",
    ".wav",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".pyc",
    ".pyo",
    ".dll",
    ".exe",
    ".so",
    ".dylib",
    ".class",
    ".jar",
    ".sqlite",
    ".db",
}
MAX_FILE_BYTES = 128 * 1024
MAX_TOTAL_BYTES = 512 * 1024
MAX_FILES = 2000


@dataclass(slots=True)
class ScanResult:
    kind: str
    summary: str
    signals: dict[str, Any] = field(default_factory=dict)
    top_level: list[str] = field(default_factory=list)
    files_scanned: int = 0
    truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "summary": self.summary,
            "signals": self.signals,
            "top_level": self.top_level,
            "files_scanned": self.files_scanned,
            "truncated": self.truncated,
        }


def _is_reparse_point(path: Path) -> bool:
    try:
        info = path.stat(follow_symlinks=False)
    except OSError:
        return True
    if stat.S_ISLNK(info.st_mode):
        return True
    attributes = getattr(info, "st_file_attributes", 0)
    return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _looks_binary(data: bytes) -> bool:
    return b"\x00" in data[:4096]


def _read_text(path: Path, remaining: int) -> tuple[str, int, bool]:
    if remaining <= 0:
        return "", 0, True
    try:
        with path.open("rb") as handle:
            data = handle.read(min(MAX_FILE_BYTES, remaining))
    except OSError:
        return "", 0, False
    binary = _looks_binary(data)
    return data.decode("utf-8", errors="replace"), len(data), binary


def scan_project(root: Path) -> ScanResult:
    root = root.resolve()
    if not root.is_dir():
        raise ValueError("项目路径不是目录。")

    files_scanned = 0
    total_bytes = 0
    truncated = False
    paths: list[str] = []
    readme = ""
    agents_found = False
    has_package_json = False
    has_pyproject = False
    has_src = False
    has_docs = False
    has_tests = False

    top_level = sorted(
        entry.name
        for entry in root.iterdir()
        if entry.name not in IGNORED_DIRS and entry.name not in IGNORED_FILES
    )[:50]

    for current, dirs, files in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        dirs[:] = sorted(
            name
            for name in dirs
            if name not in IGNORED_DIRS
            and not name.startswith(".spindle-staging-")
            and not _is_reparse_point(current_path / name)
        )
        relative_dir = current_path.relative_to(root)
        if relative_dir.parts:
            first = relative_dir.parts[0]
            if first == "src":
                has_src = True
            if first == "docs":
                has_docs = True
            if first == "tests":
                has_tests = True

        for name in sorted(files):
            if name in IGNORED_FILES or name.startswith(".spindle-staging-"):
                continue
            path = current_path / name
            if _is_reparse_point(path):
                continue
            suffix = path.suffix.lower()
            if suffix in BINARY_SUFFIXES:
                continue
            if files_scanned >= MAX_FILES:
                truncated = True
                break
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if size > MAX_FILE_BYTES:
                truncated = True
                continue
            text, read_bytes, binary = _read_text(path, MAX_TOTAL_BYTES - total_bytes)
            if binary:
                continue
            total_bytes += read_bytes
            if total_bytes >= MAX_TOTAL_BYTES:
                truncated = True
            files_scanned += 1
            relative = path.relative_to(root).as_posix()
            paths.append(relative)
            lower = relative.lower()
            if name.lower().startswith("readme") and not readme:
                readme = text[:1200]
            if name.upper() == "AGENTS.MD":
                agents_found = True
            if name == "package.json":
                has_package_json = True
            if name == "pyproject.toml":
                has_pyproject = True
            if name.startswith("test_") or name.endswith("_test.py"):
                has_tests = True

        if files_scanned >= MAX_FILES or total_bytes >= MAX_TOTAL_BYTES:
            truncated = True
            break

    if has_package_json or has_pyproject or has_src:
        kind = "software"
    elif has_docs or readme:
        kind = "docs"
    else:
        kind = "generic"

    signals = {
        "readme": readme,
        "agents_md": agents_found,
        "package_json": has_package_json,
        "pyproject": has_pyproject,
        "has_src": has_src,
        "has_docs": has_docs,
        "has_tests": has_tests,
        "sample_paths": paths[:40],
    }
    kind_label = {"software": "软件", "docs": "文档", "generic": "通用"}[kind]
    summary = (
        f"扫描 {files_scanned} 个文本文件，识别为{kind_label}项目；"
        f"top-level 包含 {', '.join(top_level[:8]) or '空目录'}。"
    )
    if truncated:
        summary += " 已达到扫描配额，结果已截断。"
    return ScanResult(
        kind=kind,
        summary=summary,
        signals=signals,
        top_level=top_level,
        files_scanned=files_scanned,
        truncated=truncated,
    )
