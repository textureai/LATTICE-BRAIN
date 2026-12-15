"""Tier-1 Markdown Working Set (`MEMORY.md`, `DECISIONS.md`, `DEAD_ENDS.md`, `OPEN_LOOPS.md`) + §7 Rules."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from braind.constants import MEMORY_FORBIDDEN_PHRASES, MEMORY_SCOPES, WORKING_SET_FILES
from braind.db.store import utcnow_iso

_SAFE_ID_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def _safe_segment(raw: str) -> str:
    cleaned = _SAFE_ID_RE.sub("_", raw.strip()).strip("._")
    if not cleaned:
        raise ValueError("Invalid empty scope identifier for working set path")
    return cleaned


def memory_application_instruction() -> str:
    """Canonical §7 instruction injected whenever memory context is provided."""
    banned = ", ".join(f'"{p}..."' for p in MEMORY_FORBIDDEN_PHRASES)
    return (
        "Memory application rules: Apply recalled context naturally without meta-commentary. "
        f"Never use phrases such as {banned}."
    )


def check_forbidden_memory_phrases(text: str) -> list[str]:
    """Return any §7 forbidden meta-commentary phrases found in `text`."""
    lowered = text.lower()
    return [p for p in MEMORY_FORBIDDEN_PHRASES if p.lower() in lowered]


class WorkingSetManager:
    """Manages inspectable per-scope Markdown Working Set files on disk."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def scope_dir(self, scope: str, scope_id: str | None = None) -> Path:
        if scope not in MEMORY_SCOPES:
            raise ValueError(f"Unknown memory scope: {scope!r}")
        if scope == "global":
            return self.root / "global"
        if not (scope_id or "").strip():
            raise ValueError(f"scope={scope!r} requires a non-empty scope_id")
        return self.root / f"{scope}s" / _safe_segment(scope_id)

    def read_file(self, scope: str, filename: str, scope_id: str | None = None) -> str:
        if filename not in WORKING_SET_FILES:
            raise ValueError(f"Unsupported working set file: {filename!r}; expected one of {WORKING_SET_FILES}")
        path = self.scope_dir(scope, scope_id) / filename
        if not path.exists():
            return ""
        return path.read_text(encoding="utf-8")

    def write_entry(
        self,
        *,
        scope: str,
        filename: str,
        entry: str,
        scope_id: str | None = None,
        mode: str = "append",
    ) -> dict[str, Any]:
        if filename not in WORKING_SET_FILES:
            raise ValueError(f"Unsupported working set file: {filename!r}")
        if mode not in ("append", "replace"):
            raise ValueError("mode must be 'append' or 'replace'")
        target_dir = self.scope_dir(scope, scope_id)
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / filename
        cleaned = entry.strip()
        if not cleaned:
            raise ValueError("Working set entry cannot be empty")

        if mode == "replace" or not path.exists():
            header = f"# {filename[:-3].replace('_', ' ').title()}\n\n"
            body = cleaned if cleaned.startswith("#") else f"{header}- [{utcnow_iso()[:19]}Z] {cleaned}\n"
            path.write_text(body, encoding="utf-8")
        else:
            existing = path.read_text(encoding="utf-8")
            sep = "" if existing.endswith("\n") else "\n"
            path.write_text(f"{existing}{sep}- [{utcnow_iso()[:19]}Z] {cleaned}\n", encoding="utf-8")

        return {
            "path": str(path),
            "scope": scope,
            "scope_id": scope_id,
            "filename": filename,
            "chars": path.stat().st_size,
        }

    def read_scope_bundle(self, scope: str, scope_id: str | None = None) -> dict[str, str]:
        bundle: dict[str, str] = {}
        for fn in WORKING_SET_FILES:
            txt = self.read_file(scope, fn, scope_id=scope_id).strip()
            if txt:
                bundle[fn] = txt
        return bundle
