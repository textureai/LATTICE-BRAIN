"""Diff Guard: enforce active Hard NML walls & multi-language Claim-Truth checks on real code diffs."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Any

from braind.db.store import BrainStore
from braind.verifiers.claim_truth import detect_code_language, verify_code

_DIFF_FILE_RE = re.compile(r"^\+\+\+\s+b/(.+)$")
_HUNK_HDR_RE = re.compile(r"^@@\s+-\d+(?:,\d+)?\s+\+(\d+)(?:,\d+)?\s+@@")
_SUPPORTED_EXTS = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".go", ".rs")
_TOKEN_RE = re.compile(r"[a-z0-9_]+", re.I)

_HOOK_MARKER = "# LATTICE-DIFF-GUARD"
_LEGACY_HOOK_MARKERS = (_HOOK_MARKER, "# LATTICE-BRAIN-DIFF-GUARD")


def parse_unified_diff(diff_text: str) -> dict[str, list[tuple[int, str]]]:
    """Parse unified git diff into `{rel_path: [(new_line_no, added_line_text), ...]}`."""
    files: dict[str, list[tuple[int, str]]] = {}
    current_file: str | None = None
    cur_line = 0

    for raw in diff_text.splitlines():
        if raw.startswith("+++ "):
            m = _DIFF_FILE_RE.match(raw)
            if m:
                current_file = m.group(1).strip()
                files.setdefault(current_file, [])
            else:
                current_file = None
            continue
        if raw.startswith("@@ "):
            hm = _HUNK_HDR_RE.match(raw)
            if hm:
                cur_line = int(hm.group(1))
            continue
        if current_file is None:
            continue
        if raw.startswith("+") and not raw.startswith("+++"):
            files[current_file].append((cur_line, raw[1:]))
            cur_line += 1
        elif raw.startswith(" "):
            cur_line += 1
    return files


def collect_git_diff(
    repo_path: str | Path,
    *,
    staged: bool = False,
    base_ref: str | None = None,
) -> tuple[str, Path]:
    """Run `git diff` safely (`shell=False`) and return `(diff_text, resolved_repo_root)`."""
    root = Path(repo_path).expanduser().resolve()
    top_proc = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=10.0,
        check=False,
    )
    if top_proc.returncode == 0 and top_proc.stdout.strip():
        root = Path(top_proc.stdout.strip()).resolve()

    cmd = ["git", "diff", "--unified=0", "--no-color"]
    if staged:
        cmd.append("--cached")
    elif base_ref:
        cmd.append(base_ref)

    proc = subprocess.run(
        cmd,
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=20.0,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git diff failed (rc={proc.returncode}): {proc.stderr.strip()}")
    return proc.stdout, root


def _line_matches_wall(line_text: str, tokens: list[str]) -> list[str]:
    """Return matched tokens if a line triggers a Hard NML wall, else empty list.

    A wall with tokens triggers when ALL of its tokens appear (case-insensitive substring or word)
    in the added line (for 1-3 tokens) or >=2 distinctive tokens co-occur in the same line.
    """
    cleaned = [t.strip().lower() for t in tokens if t and t.strip()]
    if not cleaned:
        return []
    low = line_text.lower()
    word_set = set(_TOKEN_RE.findall(low))
    matched: list[str] = []
    for tok in cleaned:
        if len(tok) <= 3:
            if tok in word_set:
                matched.append(tok)
        else:
            if tok in low:
                matched.append(tok)
    if not matched:
        return []
    if len(cleaned) == 1:
        return matched
    if len(cleaned) <= 3:
        return matched if len(matched) == len(cleaned) else []
    return matched if len(matched) >= 2 else []


def check_diff_against_project(
    store: BrainStore,
    *,
    project_id: str,
    repo_path: str | Path | None = None,
    diff_text: str | None = None,
    staged: bool = False,
    base_ref: str | None = None,
    goal_id: str | None = None,
    run_claim_truth: bool = True,
    thread_id: str = "diff_guard",
    actor: str = "diff_guard",
) -> dict[str, Any]:
    """Scan a git diff against all active project Hard NML walls + multi-language Claim-Truth checks."""
    resolved_root: Path | None = None
    if diff_text is None:
        target = Path(repo_path or ".").expanduser().resolve()
        diff_text, resolved_root = collect_git_diff(target, staged=staged, base_ref=base_ref)
    elif repo_path is not None:
        resolved_root = Path(repo_path).expanduser().resolve()

    parsed_files = parse_unified_diff(diff_text)

    with store.readonly() as conn:
        if goal_id:
            walls = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT wall_id, goal_id, statement, match_tokens_json, provenance
                    FROM nml_walls
                    WHERE active = 1 AND severity = 'hard' AND project_id = ?
                      AND (goal_id IS NULL OR goal_id = ?)
                    ORDER BY created_at ASC
                    """,
                    (project_id, goal_id),
                ).fetchall()
            ]
        else:
            walls = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT wall_id, goal_id, statement, match_tokens_json, provenance
                    FROM nml_walls
                    WHERE active = 1 AND severity = 'hard' AND project_id = ?
                    ORDER BY created_at ASC
                    """,
                    (project_id,),
                ).fetchall()
            ]

    hard_nml_violations: list[dict[str, Any]] = []
    claim_truth_findings: list[dict[str, Any]] = []
    scanned_files: list[dict[str, Any]] = []

    for rel_path, added_lines in parsed_files.items():
        file_nml_hits = 0
        for line_no, line_text in added_lines:
            for w in walls:
                try:
                    tokens = json.loads(w["match_tokens_json"])
                except (ValueError, TypeError):
                    tokens = []
                matched = _line_matches_wall(line_text, tokens)
                if matched:
                    file_nml_hits += 1
                    hard_nml_violations.append(
                        {
                            "file": rel_path,
                            "line": line_no,
                            "wall_id": w["wall_id"],
                            "wall_statement": w["statement"],
                            "matched_tokens": matched,
                            "snippet": line_text.strip()[:200],
                        }
                    )

        file_ct_hits = 0
        if run_claim_truth and rel_path.lower().endswith(_SUPPORTED_EXTS):
            source_to_check: str | None = None
            if resolved_root is not None:
                candidate = resolved_root / rel_path
                if candidate.is_file():
                    try:
                        source_to_check = candidate.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        source_to_check = None
            if source_to_check is None and added_lines:
                source_to_check = "\n".join(text for _, text in added_lines)

            if source_to_check and source_to_check.strip():
                verdict = verify_code(
                    source_to_check,
                    language=detect_code_language(filename=rel_path),
                    filename=rel_path,
                )
                if verdict.verdict == "falsified":
                    for f in verdict.evidence.get("findings", []):
                        file_ct_hits += 1
                        claim_truth_findings.append(
                            {
                                "file": rel_path,
                                "language": verdict.evidence.get("language", detect_code_language(filename=rel_path)),
                                "rule": f["rule"],
                                "line": f["line"],
                                "function": f["function"],
                                "detail": f["detail"],
                            }
                        )

        scanned_files.append(
            {
                "file": rel_path,
                "added_lines": len(added_lines),
                "hard_nml_violations": file_nml_hits,
                "claim_truth_findings": file_ct_hits,
            }
        )

    passed = (len(hard_nml_violations) == 0) and (len(claim_truth_findings) == 0)
    result = {
        "passed": passed,
        "project_id": project_id,
        "goal_id": goal_id,
        "repo_root": str(resolved_root) if resolved_root else None,
        "mode": "staged" if staged else (f"base:{base_ref}" if base_ref else "working_tree"),
        "hard_walls_checked": len(walls),
        "files_scanned_count": len(scanned_files),
        "files_scanned": scanned_files,
        "hard_nml_violations": hard_nml_violations,
        "claim_truth_findings": claim_truth_findings,
    }

    with store.transaction() as conn:
        store.append_event(
            conn,
            project_id=project_id,
            thread_id=thread_id,
            goal_id=goal_id,
            event_type="diff_checked",
            actor=actor,
            payload={
                "passed": passed,
                "files_scanned": len(scanned_files),
                "hard_walls_checked": len(walls),
                "hard_nml_violation_count": len(hard_nml_violations),
                "claim_truth_finding_count": len(claim_truth_findings),
            },
        )
    return result


def install_git_pre_commit_hook(
    repo_path: str | Path,
    *,
    project_id: str,
    braind_bin: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Install a non-destructive git pre-commit hook running `braind check-diff --staged`."""
    root = Path(repo_path).expanduser().resolve()
    git_dir_proc = subprocess.run(
        ["git", "rev-parse", "--git-dir"],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=5.0,
        check=False,
    )
    if git_dir_proc.returncode != 0:
        raise ValueError(f"Not a git repository: {root}")
    git_dir = Path(git_dir_proc.stdout.strip())
    if not git_dir.is_absolute():
        git_dir = (root / git_dir).resolve()

    hooks_dir = git_dir / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_path = hooks_dir / "pre-commit"

    resolved_bin = braind_bin or shutil.which("braind") or "braind"
    snippet = (
        f"#!/usr/bin/env bash\n"
        f"{_HOOK_MARKER}\n"
        f"set -euo pipefail\n"
        f'"{resolved_bin}" check-diff --project "{project_id}" --repo "$(git rev-parse --show-toplevel)" --staged\n'
    )

    if hook_path.exists():
        existing = hook_path.read_text(encoding="utf-8", errors="replace")
        if any(marker in existing for marker in _LEGACY_HOOK_MARKERS):
            hook_path.write_text(snippet, encoding="utf-8")
            os.chmod(hook_path, hook_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            return {"installed": True, "action": "updated", "hook_path": str(hook_path), "project_id": project_id}
        if not force:
            raise ValueError(
                f"Existing unmanaged pre-commit hook at {hook_path}; pass --force to overwrite (a .bak backup will be created)."
            )
        backup = hook_path.with_suffix(".pre-lattice.bak")
        shutil.copy2(hook_path, backup)
        hook_path.write_text(snippet, encoding="utf-8")
        os.chmod(hook_path, hook_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return {
            "installed": True,
            "action": "replaced",
            "hook_path": str(hook_path),
            "backup_path": str(backup),
            "project_id": project_id,
        }

    hook_path.write_text(snippet, encoding="utf-8")
    os.chmod(hook_path, hook_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return {"installed": True, "action": "created", "hook_path": str(hook_path), "project_id": project_id}
