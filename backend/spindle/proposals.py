from __future__ import annotations

import difflib
import shutil
import tempfile
from pathlib import Path
from typing import Any

from .config import Settings
from .framework import validate_framework
from .scanner import scan_project
from .storage import (
    Database,
    Workspace,
    new_id,
    now_iso,
    safe_relative_path,
    write_text_atomic,
)
from .templates import build_framework_payload

MAX_FILE_CONTENT = 256 * 1024
MAX_TOTAL_CONTENT = 1024 * 1024


class ProposalError(ValueError):
    pass


def _payload_errors(payload: dict[str, Any], project_id: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["提案 payload 必须是对象。"]
    files = payload.get("files")
    if not isinstance(files, list) or not files:
        return ["提案 payload.files 必须是非空列表。"]
    seen: set[str] = set()
    total = 0
    for index, item in enumerate(files):
        if not isinstance(item, dict):
            errors.append(f"files[{index}] 必须是对象。")
            continue
        path = item.get("path")
        content = item.get("content")
        if not isinstance(path, str) or not isinstance(content, str):
            errors.append(f"files[{index}] 需要字符串 path 与 content。")
            continue
        normalized = path.replace("\\", "/")
        if not normalized.startswith(".spindle/"):
            errors.append(f"提案只能写 .spindle/ 下的框架文件：{path!r}。")
            continue
        try:
            safe_relative_path(normalized)
        except ValueError as exc:
            errors.append(f"路径无效：{exc}")
            continue
        if normalized in seen:
            errors.append(f"路径重复：{path!r}。")
            continue
        seen.add(normalized)
        size = len(content.encode("utf-8"))
        total += size
        if size > MAX_FILE_CONTENT:
            errors.append(f"文件过大：{path!r}。")
    if total > MAX_TOTAL_CONTENT:
        errors.append("提案内容总大小超过限制。")
    required = {".spindle/project.yaml", ".spindle/organization.yaml"}
    missing = required - seen
    if missing:
        errors.append(f"提案缺少必需文件：{', '.join(sorted(missing))}。")

    artifact_roots = payload.get("artifact_roots")
    if not isinstance(artifact_roots, dict):
        errors.append("提案 payload.artifact_roots 必须是对象。")
    else:
        for key, value in artifact_roots.items():
            if not isinstance(key, str) or not isinstance(value, str):
                errors.append("artifact_roots 的键和值都必须是字符串。")
                continue
            try:
                normalized = safe_relative_path(value).as_posix()
            except ValueError as exc:
                errors.append(f"artifact_roots.{key} 无效：{exc}")
                continue
            if normalized.startswith(".spindle"):
                errors.append(f"artifact_roots.{key} 不能指向 .spindle。")
    if payload.get("gitignore_entry") != ".spindle/runtime/":
        errors.append("payload.gitignore_entry 必须是 .spindle/runtime/。")
    return errors


def _write_payload_files(root: Path, files: list[dict[str, str]]) -> None:
    for item in files:
        relative = safe_relative_path(item["path"])
        write_text_atomic(root / relative, item["content"])


def build_diff(project_root: Path, files: list[dict[str, str]]) -> str:
    chunks: list[str] = []
    for item in sorted(files, key=lambda value: value["path"]):
        target = project_root / safe_relative_path(item["path"])
        old = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
        old_lines = old.splitlines(keepends=False)
        new_lines = item["content"].splitlines(keepends=False)
        fromfile = f"a/{item['path']}" if target.is_file() else "/dev/null"
        tofile = f"b/{item['path']}"
        chunks.extend(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=fromfile,
                tofile=tofile,
                lineterm="",
            )
        )
        chunks.append("")
    return "\n".join(chunks).strip() + "\n"


class ProposalService:
    def __init__(self, settings: Settings, workspace: Workspace, db: Database):
        self.settings = settings
        self.workspace = workspace
        self.db = db

    def _project(self, project_id: str) -> dict[str, Any]:
        project = self.workspace.get_project(project_id)
        if project is None:
            raise KeyError(project_id)
        return project

    def _root(self, project: dict[str, Any]) -> Path:
        root = self.workspace.project_root(project)
        if not root.is_dir():
            raise ProposalError("项目路径不可用，无法生成或应用提案。")
        return root

    def validate_payload(self, project_id: str, payload: dict[str, Any]) -> list[str]:
        errors = _payload_errors(payload, project_id)
        if errors:
            return errors
        staging = Path(tempfile.mkdtemp(prefix="payload-", dir=self.settings.tmp_dir))
        try:
            _write_payload_files(staging, payload["files"])
            result = validate_framework(staging, expected_id=project_id)
            return result.errors
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def create_framework_proposal(self, project_id: str) -> dict[str, Any]:
        project = self._project(project_id)
        root = self._root(project)
        framework = validate_framework(root, expected_id=project_id)
        if framework.valid:
            raise ProposalError("项目框架已有效，不需要创建或修复。")
        pending = self.db.pending_proposal(project_id)
        if pending:
            return pending

        self.db.add_event(
            project_id,
            "framework.checked",
            {"status": framework.status, "errors": framework.errors},
        )
        scan = scan_project(root)
        payload = build_framework_payload(project, scan)
        errors = self.validate_payload(project_id, payload)
        if errors:
            raise ProposalError("模板提案未通过校验：" + "；".join(errors))
        proposal_type = (
            "framework_repair"
            if (root / ".spindle").exists()
            else "framework_create"
        )
        proposal = {
            "id": new_id("prop"),
            "project_id": project_id,
            "type": proposal_type,
            "payload": payload,
            "diff": build_diff(root, payload["files"]),
            "status": "pending",
            "created_at": now_iso(),
        }
        created = self.db.create_proposal(proposal)
        self.db.add_event(
            project_id,
            "proposal.created",
            {
                "proposal_id": created["id"],
                "type": proposal_type,
                "rationale": payload["rationale"],
            },
        )
        return created

    def edit_proposal(self, proposal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        proposal = self.db.get_proposal(proposal_id)
        if proposal is None:
            raise KeyError(proposal_id)
        if proposal["status"] != "pending":
            raise ProposalError("只有待审批提案可以编辑。")
        project = self._project(proposal["project_id"])
        root = self._root(project)
        errors = self.validate_payload(proposal["project_id"], payload)
        if errors:
            raise ProposalError("提案校验失败：" + "；".join(errors))
        updated = self.db.update_proposal(
            proposal_id,
            edited_payload=payload,
            diff=build_diff(root, payload["files"]),
            edited_at=now_iso(),
        )
        self.db.add_event(
            proposal["project_id"],
            "proposal.edited",
            {"proposal_id": proposal_id},
        )
        return updated

    def reject(self, proposal_id: str, reason: str = "") -> dict[str, Any]:
        proposal = self.db.get_proposal(proposal_id)
        if proposal is None:
            raise KeyError(proposal_id)
        if proposal["status"] != "pending":
            raise ProposalError("只有待审批提案可以驳回。")
        updated = self.db.update_proposal(
            proposal_id,
            status="rejected",
            reason=reason,
            decided_at=now_iso(),
        )
        self.db.add_event(
            proposal["project_id"],
            "proposal.rejected",
            {"proposal_id": proposal_id, "reason": reason},
        )
        return updated

    def approve(self, proposal_id: str, reason: str = "") -> dict[str, Any]:
        proposal = self.db.get_proposal(proposal_id)
        if proposal is None:
            raise KeyError(proposal_id)
        if proposal["status"] != "pending":
            raise ProposalError("只有待审批提案可以确认。")
        project = self._project(proposal["project_id"])
        self.db.update_proposal(
            proposal_id,
            decided_at=now_iso(),
            reason=reason,
        )
        self.db.add_event(
            proposal["project_id"],
            "proposal.approved",
            {"proposal_id": proposal_id},
        )
        try:
            self._apply(project, proposal["effective_payload"])
        except Exception as exc:  # noqa: BLE001 - surface the apply error to the UI
            failed = self.db.update_proposal(
                proposal_id,
                status="failed",
                reason=str(exc),
                applied_at=now_iso(),
            )
            self.db.add_event(
                proposal["project_id"],
                "proposal.failed",
                {"proposal_id": proposal_id, "error": str(exc)},
            )
            return failed
        applied = self.db.update_proposal(
            proposal_id,
            status="applied",
            applied_at=now_iso(),
            reason=reason,
        )
        self.db.add_event(
            proposal["project_id"],
            "proposal.applied",
            {"proposal_id": proposal_id},
        )
        return applied

    def _snapshot_framework(self, target: Path) -> Path:
        """Copy framework files to a temp directory for rollback.

        Runtime data is excluded: it is disposable, and copying backups into
        backups would grow without bound.
        """
        snapshot = Path(tempfile.mkdtemp(prefix="backup-", dir=self.settings.tmp_dir))
        try:
            for entry in target.iterdir():
                if entry.name == "runtime":
                    continue
                destination = snapshot / entry.name
                if entry.is_dir():
                    shutil.copytree(entry, destination)
                elif entry.is_file():
                    shutil.copy2(entry, destination)
        except Exception:
            shutil.rmtree(snapshot, ignore_errors=True)
            raise
        return snapshot

    @staticmethod
    def _restore_framework(target: Path, snapshot: Path) -> None:
        for entry in target.iterdir():
            if entry.name == "runtime":
                continue
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink(missing_ok=True)
        for entry in snapshot.iterdir():
            shutil.move(str(entry), str(target / entry.name))

    def _persist_backup(self, target: Path, snapshot: Path) -> None:
        stamp = now_iso().replace(":", "-").replace("+", "_")
        backup = target / "runtime" / "backups" / stamp
        suffix = 0
        while backup.exists():
            suffix += 1
            backup = target / "runtime" / "backups" / f"{stamp}-{suffix}"
        shutil.copytree(snapshot, backup)

    def _apply(self, project: dict[str, Any], payload: dict[str, Any]) -> None:
        errors = self.validate_payload(project["id"], payload)
        if errors:
            raise ProposalError("提案校验失败：" + "；".join(errors))
        root = self._root(project)
        target = root / ".spindle"
        staging = Path(tempfile.mkdtemp(prefix="apply-", dir=self.settings.tmp_dir))
        snapshot: Path | None = None
        existed = target.exists()
        try:
            _write_payload_files(staging, payload["files"])
            staged = validate_framework(staging, expected_id=project["id"])
            if not staged.valid:
                raise ProposalError("暂存框架校验失败：" + "；".join(staged.errors))

            try:
                if target.exists():
                    snapshot = self._snapshot_framework(target)
                    for source in (staging / ".spindle").rglob("*"):
                        if source.is_file():
                            relative = source.relative_to(staging)
                            write_text_atomic(root / relative, source.read_text(encoding="utf-8"))
                else:
                    shutil.move(str(staging / ".spindle"), str(target))

                applied = validate_framework(root, expected_id=project["id"])
                if not applied.valid:
                    raise ProposalError("应用后框架校验失败：" + "；".join(applied.errors))
                if snapshot is not None:
                    self._persist_backup(target, snapshot)
            except Exception:
                if target.exists():
                    if snapshot is not None:
                        self._restore_framework(target, snapshot)
                    elif not existed:
                        shutil.rmtree(target, ignore_errors=True)
                raise

            if project.get("managed"):
                for relative in payload.get("artifact_roots", {}).values():
                    directory = root / safe_relative_path(relative)
                    directory.mkdir(parents=True, exist_ok=True)

            if (root / ".git").exists():
                self._ensure_gitignore(root, payload["gitignore_entry"])
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            if snapshot is not None:
                shutil.rmtree(snapshot, ignore_errors=True)

    @staticmethod
    def _ensure_gitignore(root: Path, entry: str) -> None:
        path = root / ".gitignore"
        existing = path.read_text(encoding="utf-8") if path.is_file() else ""
        lines = [line.strip() for line in existing.splitlines()]
        if entry in lines:
            return
        separator = "" if not existing or existing.endswith("\n") else "\n"
        path.write_text(f"{existing}{separator}{entry}\n", encoding="utf-8")
