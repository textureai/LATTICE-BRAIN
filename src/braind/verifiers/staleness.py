"""Code-change staleness tracking: bind witnesses to git HEAD and watched file SHA-256 digests."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from typing import Any


def file_sha256(path: Path) -> str | None:
    """Return hex SHA-256 of a file, or None if missing/unreadable."""
    try:
        if not path.is_file():
            return None
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _run_git(args: list[str], cwd: Path) -> str | None:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        if proc.returncode != 0:
            return None
        return proc.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None


def capture_code_fingerprint(
    *,
    repo_root: str | Path | None = None,
    watch_paths: list[str] | None = None,
) -> dict[str, Any] | None:
    """Capture git HEAD + exact SHA-256 digests of watched/modified files for a witness.

    Returns None only if neither `repo_root` nor `watch_paths` is supplied.
    """
    if not repo_root and not watch_paths:
        return None

    root_path: Path | None = None
    git_head: str | None = None
    if repo_root:
        candidate = Path(repo_root).expanduser().resolve()
        if candidate.exists():
            top = _run_git(["rev-parse", "--show-toplevel"], candidate)
            root_path = Path(top).resolve() if top else candidate
            git_head = _run_git(["rev-parse", "HEAD"], root_path)

    watched_hashes: dict[str, str] = {}
    missing_paths: list[str] = []

    raw_paths = list(watch_paths or [])
    # If repo_root is provided with no explicit watch_paths, auto-track currently dirty git files
    if root_path and not raw_paths:
        status_out = _run_git(["status", "--porcelain"], root_path)
        if status_out:
            for line in status_out.splitlines():
                if len(line) >= 4:
                    rel = line[3:].strip()
                    if " -> " in rel:
                        rel = rel.split(" -> ", 1)[1].strip()
                    if rel:
                        raw_paths.append(rel)

    for raw in raw_paths:
        p = Path(raw).expanduser()
        if not p.is_absolute() and root_path is not None:
            resolved = (root_path / p).resolve()
            key = str(p)
        else:
            resolved = p.resolve()
            if root_path is not None:
                try:
                    key = str(resolved.relative_to(root_path))
                except ValueError:
                    key = str(resolved)
            else:
                key = str(resolved)
        digest = file_sha256(resolved)
        if digest is None:
            missing_paths.append(key)
        else:
            watched_hashes[key] = digest

    return {
        "repo_root": str(root_path) if root_path else None,
        "git_head": git_head,
        "watched_files": watched_hashes,
        "missing_at_capture": missing_paths,
    }


def evaluate_fingerprint_staleness(fingerprint: dict[str, Any] | None) -> dict[str, Any]:
    """Check whether a witness's captured code fingerprint has drifted on disk.

    Staleness triggers when:
    - Any watched file's SHA-256 changed or was deleted on disk; OR
    - No watched files were captured, `git_head` was captured, and the repo's HEAD moved.
    """
    if not fingerprint:
        return {"stale": False, "reasons": [], "changed_files": [], "deleted_files": []}

    repo_root_str = fingerprint.get("repo_root")
    root_path = Path(repo_root_str) if repo_root_str else None
    watched = fingerprint.get("watched_files") or {}
    captured_head = fingerprint.get("git_head")

    changed_files: list[str] = []
    deleted_files: list[str] = []
    reasons: list[str] = []

    for rel_or_abs, expected_sha in watched.items():
        p = Path(rel_or_abs)
        target = p if p.is_absolute() or root_path is None else (root_path / p)
        current_sha = file_sha256(target)
        if current_sha is None:
            deleted_files.append(rel_or_abs)
            reasons.append(f"file_deleted:{rel_or_abs}")
        elif current_sha != expected_sha:
            changed_files.append(rel_or_abs)
            reasons.append(f"file_modified:{rel_or_abs}")

    head_changed = False
    current_head: str | None = None
    if root_path and root_path.exists() and captured_head:
        current_head = _run_git(["rev-parse", "HEAD"], root_path)
        if current_head and current_head != captured_head:
            head_changed = True
            if not watched:
                reasons.append(f"git_head_changed:{captured_head[:8]}->{current_head[:8]}")

    return {
        "stale": bool(reasons),
        "reasons": reasons,
        "changed_files": changed_files,
        "deleted_files": deleted_files,
        "head_changed": head_changed,
        "captured_head": captured_head,
        "current_head": current_head,
    }
