"""Tests for #4 (Dreaming review cockpit + HTTP + panel), #7 (Portable Export/Import + PR Audit), and v1.2->v1.3 migration."""

from __future__ import annotations

import json
import sqlite3
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

from braind.config import BrainConfig, StorageConfig
from braind.db.store import BrainStore
from braind.mcp_server.server import create_mcp_server
from braind.observability.http_server import create_telemetry_server
from braind.observability.panel_viz import export_audit_panel, export_dream_panel, render_dream_panel_html
from braind.plr.models import EvidenceRequirement, GoalCompileInput, NMLWallInput, ObligationInput, SatisfactionSpec
from braind.portability import export_project_bundle, import_project_bundle, render_pr_audit_markdown
from braind.runtime import BrainRuntime


def _make_runtime(tmp_path: Path, name: str = "brain.db") -> BrainRuntime:
    cfg = BrainConfig(
        storage=StorageConfig(
            db_path=str(tmp_path / name),
            working_set_root=str(tmp_path / f"ws_{name}"),
        )
    )
    return BrainRuntime(cfg)


def test_dreaming_review_board_http_and_panel(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    # Create and close a verified goal so Idle Dreaming has a real candidate
    comp = rt.plr.compile_goal(
        GoalCompileInput(
            project_id="dream-proj",
            thread_id="t1",
            title="Harden WAL checkpoints </script><img onerror=alert(1)>",
            goal_text="Ensure WAL checkpointing runs cleanly",
            binding_constraint="engineering_representation",
            minimal_floor="checkpoint succeeds",
            cheapest_kill_test="python3 -c 'print(1)'",
            obligations=[
                ObligationInput(
                    ref="o1",
                    kind="leaf",
                    title="Verify checkpoint",
                    satisfaction=SatisfactionSpec(description="Deterministic verification command passes with exit 0", evidence=EvidenceRequirement(witness_kind="deterministic_test")),
                    falsification_condition="checkpoint fails",
                )
            ],
        )
    )
    rt.plr.verify_command(
        goal_id=comp["goal_id"],
        obligation_id=comp["obligations"]["o1"],
        argv=[sys.executable, "-c", "print('ok')"],
    )
    rt.plr.close_goal(comp["goal_id"], scope_statement="WAL ok", what_breaks_it="disk full")

    # 1. Scan queues proposal without mutating canonical memory
    scan = rt.dreaming.run_scan(project_id="dream-proj")
    assert len(scan["created_proposal_ids"]) == 1
    assert scan["memory_mutated"] is False
    pid = scan["created_proposal_ids"][0]

    board = rt.dreaming.get_dream_board(project_id="dream-proj")
    assert board["by_status"]["pending"] == 1
    assert board["by_kind"]["memory_candidate"] == 1

    # 2. Panel XSS-escapes `</script>` and writes cleanly
    html = render_dream_panel_html(board, last_action=scan)
    assert "IDLE DREAMING REVIEW" in html
    assert "</script><img" not in html
    assert "<\\/script>" in html
    panel_file = export_dream_panel(board, tmp_path / "dream.html")
    assert panel_file.exists()

    # 3. Live HTTP `/dream`, `/api/dream`, and `POST /api/dream/review`
    srv = create_telemetry_server(rt, host="127.0.0.1", port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/dream?project_id=dream-proj") as resp:
            assert resp.status == 200
            body = resp.read().decode("utf-8")
            assert "Dream Proposal Queue" in body

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/dream?project_id=dream-proj") as resp:
            api_board = json.loads(resp.read().decode("utf-8"))
            assert api_board["by_status"]["pending"] == 1

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/dream/review",
            data=json.dumps({"proposal_id": pid, "approve": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            rev = json.loads(resp.read().decode("utf-8"))
            assert rev["status"] == "approved"
            assert rev["written_memory_id"]
    finally:
        srv.shutdown()
        srv.server_close()

    # Canonical memory now contains the approved lesson
    recalled = rt.memory.recall(query="WAL checkpoints", project_id="dream-proj")
    assert len(recalled["items"]) >= 1


def test_portable_export_pr_audit_and_idempotent_import(tmp_path: Path) -> None:
    src = _make_runtime(tmp_path, "src.db")
    comp = src.plr.compile_goal(
        GoalCompileInput(
            project_id="port-proj",
            thread_id="t1",
            title="Ship portable audit",
            goal_text="Export and re-import full epistemic state across machines",
            binding_constraint="engineering_representation",
            minimal_floor="round-trip matches",
            cheapest_kill_test="compare row counts",
            nml_walls=[
                NMLWallInput(severity="hard", statement="No silent fallbacks", match_tokens=["except: pass"])
            ],
            obligations=[
                ObligationInput(
                    ref="o1",
                    kind="leaf",
                    title="Verify export checksum",
                    satisfaction=SatisfactionSpec(description="Deterministic verification command passes with exit 0", evidence=EvidenceRequirement(witness_kind="deterministic_test")),
                    falsification_condition="checksum mismatch",
                )
            ],
        )
    )
    src.plr.verify_command(
        goal_id=comp["goal_id"],
        obligation_id=comp["obligations"]["o1"],
        argv=[sys.executable, "-c", "print('verified')"],
    )
    src.memory.remember(
        scope="project",
        project_id="port-proj",
        item_type="decision",
        title="Bundle format",
        content_text="Use canonical JSON + SHA-256 checksum for cross-machine portability.",
        source_ref="design",
    )
    deleted = src.memory.remember(
        scope="project",
        project_id="port-proj",
        item_type="fact",
        title="Secret draft",
        content_text="Should NOT be exported after forget()",
        source_ref="draft",
    )
    src.memory.forget(deleted["memory_id"], reason="not needed")

    bundle = export_project_bundle(src.store, project_id="port-proj")
    assert bundle["counts"]["goals"] == 1
    assert bundle["counts"]["obligations"] == 1
    assert bundle["counts"]["witnesses"] == 1
    assert bundle["counts"]["nml_walls"] == 1
    assert bundle["counts"]["memory_items"] == 1  # tombstoned item excluded!

    md = render_pr_audit_markdown(bundle)
    assert "LATTICE-BRAIN Epistemic PR Audit" in md
    assert "server_executed" in md
    assert "No silent fallbacks" in md

    audit_html = export_audit_panel(bundle, tmp_path / "audit.html")
    assert audit_html.exists()
    assert "Portable Verification Ledger" in audit_html.read_text(encoding="utf-8")

    # Tampered checksum must fail loudly
    tampered = json.loads(json.dumps(bundle))
    tampered["data"]["goals"][0]["title"] = "Tampered!"
    dst = _make_runtime(tmp_path, "dst.db")
    with pytest.raises(ValueError, match="checksum mismatch"):
        import_project_bundle(dst.store, dst.memory, tampered)

    # Clean import into fresh DB succeeds and re-indexes memory FTS5 + vectors
    imp1 = import_project_bundle(dst.store, dst.memory, bundle)
    assert imp1["inserted"]["goals"] == 1
    assert imp1["inserted"]["witnesses"] == 1
    assert imp1["inserted"]["memory_items"] == 1

    recalled = dst.memory.recall(query="SHA-256 checksum portability", project_id="port-proj")
    assert len(recalled["items"]) == 1

    # Re-importing the exact same bundle is 100% idempotent
    imp2 = import_project_bundle(dst.store, dst.memory, bundle)
    assert imp2["inserted"]["goals"] == 0
    assert imp2["skipped"]["goals"] == 1


def test_v120_to_v130_migration_preserves_rows_and_seq(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_v120.db"
    # Simulate an existing v1.2.0 DB lacking `witnesses.code_fingerprint_json` and lacking v1.3.0 run_events
    store1 = BrainStore(db_path)
    with store1.transaction() as conn:
        store1.append_event(
            conn,
            project_id="mig-proj",
            thread_id="t1",
            event_type="goal_compiled",
            actor="legacy",
            payload={"k": "v"},
        )
        # Downgrade `run_events` CHECK & drop `code_fingerprint_json` on a copy to simulate v1.2.0
        conn.execute("CREATE TABLE witnesses_old AS SELECT witness_id, goal_id, obligation_id, branch_id, witness_kind, verdict, confidence, confidence_basis, independence_group, source_artifact_id, payload_json, payload_sha256, created_at FROM witnesses")
        conn.execute("DROP TABLE witnesses")
        conn.execute("ALTER TABLE witnesses_old RENAME TO witnesses")
        conn.execute(
            """
            CREATE TABLE run_events_old (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL UNIQUE,
                project_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                goal_id TEXT,
                event_type TEXT NOT NULL CHECK (event_type IN ('goal_compiled', 'mcl_reflection_steered')),
                actor TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute("INSERT INTO run_events_old SELECT * FROM run_events")
        conn.execute("DROP TABLE run_events")
        conn.execute("ALTER TABLE run_events_old RENAME TO run_events")

    # Re-opening with BrainStore must migrate cleanly without losing seq=1
    store2 = BrainStore(db_path)
    with store2.transaction() as conn:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(witnesses)").fetchall()}
        assert "code_fingerprint_json" in cols
        store2.append_event(
            conn,
            project_id="mig-proj",
            thread_id="t1",
            event_type="bundle_imported",
            actor="migrated",
            payload={"ok": True},
        )
    evts = store2.list_events(project_id="mig-proj")
    assert [e["seq"] for e in evts] == [1, 2]
    assert evts[1]["event_type"] == "bundle_imported"


def test_mcp_exposes_all_new_tools(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    mcp = create_mcp_server(rt)
    tool_names = set(mcp._tool_manager._tools.keys())  # type: ignore[attr-defined]
    expected_new = {
        "plr_verify_command",
        "plr_check_staleness",
        "plr_check_diff",
        "memory_dream_review",
        "brain_export",
        "brain_diagnostics",
    }
    assert expected_new.issubset(tool_names)
    assert len(tool_names) >= 29
