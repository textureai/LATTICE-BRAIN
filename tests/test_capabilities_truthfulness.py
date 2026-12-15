"""Conformance test: CAPABILITIES.json truthfulness gate (zero inflated or stubbed claims)."""

from __future__ import annotations

import importlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_capabilities_registry_is_truthful():
    data = json.loads((ROOT / "CAPABILITIES.json").read_text(encoding="utf-8"))
    subs = data["subsystems"]
    ids = [s["id"] for s in subs]
    assert len(ids) == len(set(ids)), "Duplicate subsystem IDs in CAPABILITIES.json"

    for s in subs:
        status = s["status"]
        pct = s["completeness_percent"]
        assert status in ("specified", "in_progress", "partial", "implemented", "deprecated")
        if status == "implemented":
            assert pct >= 80
            assert s["owner_module"], f"{s['id']} marked implemented without owner_module"
            importlib.import_module(s["owner_module"])
            test_path = ROOT / s["test_file"]
            assert test_path.exists() and test_path.stat().st_size > 0, f"Missing test file for {s['id']}"
        elif status == "specified":
            assert pct == 0, f"Unbuilt future phase {s['id']} must have completeness_percent=0"
