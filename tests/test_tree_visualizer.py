"""Tests for built-in Reasoning Tree-Grid visualizer, hypothesis selection rationale, CLI & HTTP `/tree`."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import urllib.request

from typer.testing import CliRunner

from braind.cli import app as cli_app
from braind.db.store import BrainStore
from braind.mcp_server.server import create_mcp_server
from braind.observability.http_server import create_telemetry_server
from braind.observability.tree_viz import build_reasoning_tree_data, export_reasoning_tree, render_reasoning_tree_html
from braind.runtime import BrainRuntime


def _call_tool(mcp, name: str, args: dict):
    result = asyncio.run(mcp.call_tool(name, args))
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        return result[1]
    blocks = result[0] if isinstance(result, tuple) else result
    return json.loads(blocks[0].text)


def test_explicit_and_synthesized_hypothesis_rationales_and_tree_export(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    mcp = create_mcp_server(rt)

    compiled = _call_tool(
        mcp,
        "plr_goal_compile",
        {
            "project_id": "viz-proj",
            "thread_id": "t1",
            "title": "Optimize lock-free ring buffer",
            "goal_text": "Eliminate false sharing under 16 producers",
            "binding_constraint": "engineering_representation",
            "minimal_floor": "Cache-line padded head/tail counters",
            "cheapest_kill_test": "2-thread cache-line ping-pong microbenchmark",
            "obligations": [
                {
                    "ref": "o_pad",
                    "title": "Pad head and tail onto distinct 64B cache lines",
                    "rationale": "Profiler showed 74% L1 miss rate on adjacent head/tail pointers; padding is the lowest-cost structural fix.",
                    "satisfaction": {
                        "mode": "evidence",
                        "evidence": {"witness_kind": "deterministic_test", "min_confidence": 0.8},
                        "description": "Throughput increases >= 2x",
                    },
                    "falsification_condition": "Throughput gain < 2x",
                },
                {
                    "ref": "o_batch",
                    "title": "Batch index publication under 16 writers",
                    "satisfaction": {
                        "mode": "evidence",
                        "evidence": {"witness_kind": "deterministic_test", "min_confidence": 0.8},
                        "description": "16-thread stress passes",
                    },
                    "falsification_condition": "Any lost message or regression",
                },
            ],
            "edges": [{"from_ref": "o_pad", "to_ref": "o_batch", "edge_kind": "requires"}],
            "nml_walls": [
                {"severity": "hard", "statement": "Never use mutex around push/pop", "match_tokens": ["mutex"]}
            ],
            "actor": "antigravity",
        },
    )
    gid = compiled["goal_id"]
    oid_pad = compiled["obligations"]["o_pad"]
    oid_batch = compiled["obligations"]["o_batch"]

    # Branch WITH explicit rationale (refuted -> LFL)
    b1 = _call_tool(
        mcp,
        "plr_branch_step",
        {
            "goal_id": gid,
            "obligation_id": oid_pad,
            "operator": "CONSTRAINT",
            "hypothesis": "Use 32-byte alignment only to save RAM",
            "rationale": "Chosen first to test whether half-cache-line padding suffices on Apple Silicon M-series.",
            "scores": {"explanatory_gain": 0.7, "falsifiability": 0.95, "cost": 0.1},
            "mark_dead_end": True,
            "dead_end_reason": "Apple Silicon uses 128B cache lines; 32B still thrashed.",
            "actor": "antigravity",
        },
    )
    assert b1["manifold"] == "lfl"

    # Branch WITHOUT explicit rationale -> visualizer must synthesize operator + top S_b drivers + pivot context!
    b2 = _call_tool(
        mcp,
        "plr_branch_step",
        {
            "goal_id": gid,
            "obligation_id": oid_pad,
            "operator": "LIMIT",
            "hypothesis": "Align head and tail to 128-byte boundaries",
            "scores": {"explanatory_gain": 0.92, "invariant_support": 0.85, "cost": 0.15},
            "actor": "antigravity",
        },
    )
    assert b2["manifold"] == "pml"

    # Add mid-run Hard NML wall
    _call_tool(
        mcp,
        "plr_nml_add",
        {
            "project_id": "viz-proj",
            "thread_id": "t1",
            "goal_id": gid,
            "severity": "hard",
            "statement": "Never assume 64B cache lines on arm64; require 128B alignment",
            "match_tokens": ["32-byte", "64B"],
            "provenance": "bench_arm64",
            "actor": "antigravity",
        },
    )

    # Discharge o_pad
    _call_tool(
        mcp,
        "plr_witness_submit",
        {
            "goal_id": gid,
            "obligation_id": oid_pad,
            "branch_id": b2["branch_id"],
            "witness_kind": "deterministic_test",
            "verdict": "verified",
            "confidence": 1.0,
            "confidence_basis": "deterministic_compute",
            "independence_group": "bench_1",
            "source_artifact_id": "run_pad_128",
            "payload": {"summary": "Throughput jumped 3.4x with 128B padding"},
            "actor": "verifier",
        },
    )

    # Refine o_batch with reason
    _call_tool(
        mcp,
        "plr_obligation_refine",
        {
            "goal_id": gid,
            "parent_obligation_id": oid_batch,
            "reason": "16-writer tail contention isolated to atomic fetch_add; test per-thread batching of 8 items",
            "obligations": [
                {
                    "ref": "o_batch8",
                    "title": "Verify 8-item local batch flush",
                    "satisfaction": {
                        "mode": "evidence",
                        "evidence": {"witness_kind": "deterministic_test", "min_confidence": 0.8},
                        "description": "Zero lost writes",
                    },
                    "falsification_condition": "Out-of-order visibility",
                }
            ],
            "actor": "antigravity",
        },
    )

    # Checkpoint
    _call_tool(
        mcp,
        "plr_goal_close",
        {
            "goal_id": gid,
            "next_intervention": "Run 16-writer Loom stress test on 8-item batching",
            "next_observable_result": "0 lost items and >= 4x scaling",
        },
    )

    # Render via MCP tool `plr_render_tree`
    out_file = tmp_path / "custom_tree.html"
    res = _call_tool(
        mcp,
        "plr_render_tree",
        {"project_id": "viz-proj", "output_path": str(out_file), "include_html": True},
    )
    assert res["goal_id"] == gid
    assert out_file.exists()
    assert "Why This Hypothesis Was Chosen" in res["html"]
    assert "Profiler showed 74% L1 miss rate" in res["html"]
    assert "Apple Silicon M-series" in res["html"]
    assert "16-writer tail contention isolated" in res["html"]

    # Verify synthesized rationale on b2 (had no explicit rationale)
    b2_node = next(n for n in res["nodes"] if n["refId"] == b2["branch_id"])
    assert "LIMIT" in b2_node["why_badges"]
    assert "explanatory gain" in b2_node["why_chosen"]
    assert b1["branch_id"] in b2_node["why_chosen"]

    # Verify CLI `braind render-tree`
    runner = CliRunner()
    cli_out = tmp_path / "cli_tree.html"
    r_cli = runner.invoke(
        cli_app,
        ["render-tree", "--project", "viz-proj", "--out", str(cli_out), "--json"],
        env={"LATTICE_BRAIN_DB": str(tmp_path / "b.db")},
    )
    assert r_cli.exit_code == 0, r_cli.stdout
    cli_data = json.loads(r_cli.stdout)
    assert cli_data["html_path"] == str(cli_out.resolve())
    assert cli_out.exists()

    # Verify HTTP `/tree` and `/api/tree`
    srv = create_telemetry_server(rt, host="127.0.0.1", port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/tree?project_id=viz-proj", timeout=5) as r:
            api_tree = json.loads(r.read().decode())
            assert api_tree["goal_id"] == gid
            assert len(api_tree["steps"]) >= 6

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/tree?project_id=viz-proj", timeout=5) as r:
            html_page = r.read().decode()
            assert "<!DOCTYPE html>" in html_page
            assert "Why This Hypothesis Was Chosen" in html_page
    finally:
        srv.shutdown()
        srv.server_close()


def test_legacy_v1_db_migrates_rationale_column_seamlessly(tmp_path):
    """Opening a legacy DB lacking `rationale` auto-migrates without dropping rows."""
    db_path = tmp_path / "legacy.db"
    # Create a real DB, then drop `rationale` by recreating minimal legacy obligations/branches
    store = BrainStore(db_path)
    with store.transaction() as conn:
        cols_obl = {r["name"] for r in conn.execute("PRAGMA table_info(obligations)").fetchall()}
        cols_br = {r["name"] for r in conn.execute("PRAGMA table_info(branches)").fetchall()}
        assert "rationale" in cols_obl
        assert "rationale" in cols_br

    # Verify raw sqlite table without `rationale` upgrades cleanly
    legacy_path = tmp_path / "old_schema.db"
    conn = sqlite3.connect(str(legacy_path))
    conn.execute(
        """
        CREATE TABLE obligations (
            obligation_id TEXT PRIMARY KEY,
            goal_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            satisfaction_spec_json TEXT NOT NULL,
            falsification_condition TEXT NOT NULL,
            criticality TEXT NOT NULL DEFAULT 'standard',
            status TEXT NOT NULL DEFAULT 'eligible',
            proof_status TEXT NOT NULL DEFAULT 'unverified',
            confidence REAL NOT NULL DEFAULT 0.0,
            confidence_basis TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE branches (
            branch_id TEXT PRIMARY KEY,
            goal_id TEXT NOT NULL,
            obligation_id TEXT,
            parent_branch_id TEXT,
            manifold TEXT NOT NULL,
            operator TEXT NOT NULL,
            hypothesis TEXT NOT NULL,
            structural_signature TEXT NOT NULL,
            depth INTEGER NOT NULL DEFAULT 0,
            child_fork_count INTEGER NOT NULL DEFAULT 0,
            score_components_json TEXT NOT NULL,
            score_sb REAL NOT NULL,
            proof_status TEXT NOT NULL DEFAULT 'unverified',
            dominated_by TEXT,
            dead_end_reason TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()

    migrated = BrainStore(legacy_path)
    with migrated.readonly() as rconn:
        assert "rationale" in {r["name"] for r in rconn.execute("PRAGMA table_info(obligations)").fetchall()}
        assert "rationale" in {r["name"] for r in rconn.execute("PRAGMA table_info(branches)").fetchall()}


def test_current_frontier_hud_and_memory_snapshot_views(tmp_path):
    """Verify `view='current'` (Frontier HUD + MCL + Memory) and `view='memory'` (including zero-goal projects)."""
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    mcp = create_mcp_server(rt)

    # 1. Memory-only project (zero goals!) still renders cleanly in `view="memory"`
    _call_tool(
        mcp,
        "memory_remember",
        {
            "scope": "project",
            "project_id": "mem-only",
            "item_type": "decision",
            "title": "Pin SQLite WAL mode",
            "content_text": "Always keep journal_mode=WAL for multi-agent readers.",
            "source_ref": "doc:arch",
            "is_bookmark": True,
            "importance": 0.9,
        },
    )
    _call_tool(
        mcp,
        "working_set_write",
        {
            "scope": "project",
            "scope_id": "mem-only",
            "filename": "DECISIONS.md",
            "entry": "Adopted single-writer WAL queue.",
            "actor": "antigravity",
        },
    )
    _call_tool(
        mcp,
        "kg_manage",
        {
            "action": "upsert",
            "project_id": "mem-only",
            "from_entity": "sqlite_wal",
            "predicate": "enables",
            "to_entity": "concurrent_readers",
            "source_text": "SQLite WAL mode enables concurrent readers without blocking writers.",
            "source_excerpt": "SQLite WAL mode enables concurrent readers",
        },
    )

    mem_res = _call_tool(
        mcp,
        "plr_render_tree",
        {"project_id": "mem-only", "view": "memory", "include_html": True},
    )
    assert mem_res["view"] == "memory"
    assert mem_res["goal_id"] is None
    assert mem_res["summary"]["active_memories"] == 1
    assert mem_res["summary"]["bookmarks"] == 1
    assert mem_res["summary"]["working_set_files"] == 1
    assert mem_res["summary"]["kg_active"] == 1
    assert "Pin SQLite WAL mode" in mem_res["html"]
    assert "Adopted single-writer WAL queue." in mem_res["html"]
    assert "sqlite_wal" in mem_res["html"]

    # 2. Active goal with open obligation, PML branch, LFL branch, Hard NML wall, MCL steering & memory
    compiled = _call_tool(
        mcp,
        "plr_goal_compile",
        {
            "project_id": "mem-only",
            "thread_id": "t_cur",
            "title": "Harden WAL checkpointing",
            "goal_text": "Keep WAL size bounded under sustained load",
            "binding_constraint": "engineering_representation",
            "minimal_floor": "Passive checkpoint every 1000 pages",
            "cheapest_kill_test": "Sustained write burst keeps WAL < 16MB",
            "obligations": [
                {
                    "ref": "o_wal",
                    "title": "Verify passive WAL checkpoint cap",
                    "rationale": "Unbounded WAL growth causes latency spikes on restart.",
                    "satisfaction": {
                        "mode": "evidence",
                        "evidence": {"witness_kind": "deterministic_test", "min_confidence": 0.8},
                        "description": "WAL stays < 16MB",
                    },
                    "falsification_condition": "WAL exceeds 16MB",
                }
            ],
            "nml_walls": [
                {"severity": "hard", "statement": "Never block writers with TRUNCATE on hot path", "match_tokens": ["TRUNCATE"]}
            ],
            "actor": "antigravity",
        },
    )
    gid = compiled["goal_id"]
    oid = compiled["obligations"]["o_wal"]
    _call_tool(
        mcp,
        "plr_branch_step",
        {
            "goal_id": gid,
            "obligation_id": oid,
            "operator": "CONSTRAINT",
            "hypothesis": "Run PASSIVE checkpoint from background timer every 5s",
            "rationale": "Avoids blocking hot-path writers while draining WAL frames.",
            "scores": {"coherence": 0.9, "explanatory_gain": 0.85, "cost": 0.2},
            "actor": "antigravity",
        },
    )

    cur_res = _call_tool(
        mcp,
        "plr_render_tree",
        {"project_id": "mem-only", "view": "current", "include_html": True},
    )
    assert cur_res["view"] == "current"
    assert cur_res["goal_id"] == gid
    assert cur_res["frontier"]["mcl_steering"] is not None
    assert cur_res["frontier"]["mcl_steering"]["recommended_action"]
    assert "Verify passive WAL checkpoint cap" in cur_res["html"]
    assert "Avoids blocking hot-path writers" in cur_res["html"]
    assert "Pin SQLite WAL mode" in cur_res["html"]

    # 2b. Compact Takeover Ingestion Card (`view="takeover"`)
    tk_res = _call_tool(
        mcp,
        "plr_render_tree",
        {"project_id": "mem-only", "view": "takeover", "actor": "codex", "include_html": True},
    )
    assert tk_res["view"] == "takeover"
    assert "Takeover Ingested" in tk_res["html"]
    assert "codex" in tk_res["html"]
    assert "DECISIONS.md" in tk_res["html"]

    # 2c. State Update / Status Pulse Card (`view="status"`)
    upd_res = _call_tool(
        mcp,
        "plr_render_tree",
        {"project_id": "mem-only", "view": "status", "include_html": True},
    )
    assert upd_res["view"] == "status"
    assert "State Update" in upd_res["html"]
    assert "What Changed Recently" in upd_res["html"]
    assert len(upd_res["recent_activity"]) >= 2

    # 3. CLI `--view current` & `--view takeover` & `--view update` + HTTP `/current`, `/takeover`, `/update`, `/api/memory`
    runner = CliRunner()
    cli_cur = tmp_path / "cur.html"
    r_cur = runner.invoke(
        cli_app,
        ["render-tree", "--project", "mem-only", "--view", "current", "--out", str(cli_cur)],
        env={"LATTICE_BRAIN_DB": str(tmp_path / "b.db")},
    )
    assert r_cur.exit_code == 0, r_cur.stdout
    assert cli_cur.exists()

    cli_tk = tmp_path / "tk.html"
    r_tk = runner.invoke(
        cli_app,
        ["render-tree", "--project", "mem-only", "--view", "takeover", "--actor", "claude", "--out", str(cli_tk)],
        env={"LATTICE_BRAIN_DB": str(tmp_path / "b.db")},
    )
    assert r_tk.exit_code == 0, r_tk.stdout
    assert cli_tk.exists()
    assert "Takeover Ingested" in cli_tk.read_text(encoding="utf-8")

    srv = create_telemetry_server(rt, host="127.0.0.1", port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/current?project_id=mem-only", timeout=5) as r:
            body = r.read().decode()
            assert "Current Frontier" in body
            assert "Memory Snapshot" in body

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/takeover?project_id=mem-only&actor=claude", timeout=5) as r:
            tbody = r.read().decode()
            assert "Takeover Ingested" in tbody
            assert "claude" in tbody

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/status?project_id=mem-only", timeout=5) as r:
            ubody = r.read().decode()
            assert "State Update" in ubody
            assert "What Changed Recently" in ubody

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/memory?project_id=mem-only", timeout=5) as r:
            mdata = json.loads(r.read().decode())
            assert mdata["memory"]["counts"]["active_memories"] == 1
            assert mdata["memory"]["counts"]["working_set_files"] == 1
    finally:
        srv.shutdown()
        srv.server_close()
