"""End-to-end MCP tool/resource round-trip, mid-thread provider switch, CLI & HTTP/SSE telemetry tests."""

from __future__ import annotations

import asyncio
import json
import threading
import urllib.request

from typer.testing import CliRunner

from braind.cli import app as cli_app
from braind.mcp_server.server import create_mcp_server
from braind.observability.http_server import create_telemetry_server
from braind.runtime import BrainRuntime


def _call_tool(mcp, name: str, args: dict):
    result = asyncio.run(mcp.call_tool(name, args))
    # FastMCP returns (list[ContentBlock], structured_dict) or list[ContentBlock]
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        return result[1]
    blocks = result[0] if isinstance(result, tuple) else result
    return json.loads(blocks[0].text)


def test_mcp_full_lifecycle_and_mid_thread_provider_switch(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    mcp = create_mcp_server(rt)

    # Verify all 19 tools are registered
    tools = asyncio.run(mcp.list_tools())
    tool_names = {t.name for t in tools}
    expected_tools = {
        "brain_context_pack",
        "plr_goal_compile",
        "plr_obligation_refine",
        "plr_goal_revise",
        "plr_nml_add",
        "plr_branch_step",
        "plr_witness_submit",
        "plr_repair_obligation",
        "plr_goal_close",
        "plr_coherence_reset",
        "plr_render_tree",
        "portal_check",
        "portal_transport",
        "memory_recall",
        "memory_remember",
        "memory_forget",
        "memory_restore",
        "working_set_write",
        "project_todo",
        "master_rules",
        "kg_manage",
        "claim_truth_check",
    }
    assert expected_tools.issubset(tool_names)

    # --- Agent A (e.g. Claude Code) compiles goal, logs hard wall, dead end & memory ---
    compiled = _call_tool(
        mcp,
        "plr_goal_compile",
        {
            "project_id": "repo_x",
            "thread_id": "thread_99",
            "title": "Fix race condition",
            "goal_text": "Make cache refresh atomic without global lock",
            "binding_constraint": "engineering_representation",
            "minimal_floor": "Atomic pointer swap",
            "cheapest_kill_test": "100-thread stress test",
            "obligations": [
                {
                    "ref": "atomic",
                    "title": "Zero torn reads under 100 threads",
                    "satisfaction": {
                        "mode": "evidence",
                        "evidence": {"witness_kind": "deterministic_test", "min_confidence": 0.80},
                        "description": "Stress test passes",
                    },
                    "falsification_condition": "Any torn read or deadlock",
                }
            ],
            "nml_walls": [
                {"severity": "hard", "statement": "Never use global mutex lock", "match_tokens": ["global mutex"]}
            ],
            "actor": "claude_code",
        },
    )
    gid = compiled["goal_id"]
    oid = compiled["obligations"]["atomic"]

    dead = _call_tool(
        mcp,
        "plr_branch_step",
        {
            "goal_id": gid,
            "obligation_id": oid,
            "operator": "FORWARD",
            "hypothesis": "Wrap entire cache in global mutex lock",
            "actor": "claude_code",
        },
    )
    assert dead["accepted"] is False
    assert dead["code"] == "HARD_NML_VIOLATED"

    _call_tool(
        mcp,
        "working_set_write",
        {
            "scope": "project",
            "scope_id": "repo_x",
            "filename": "DECISIONS.md",
            "entry": "Adopt copy-on-write immutable snapshot swap",
            "actor": "claude_code",
        },
    )

    # --- Mid-thread switch in T3 Code to Agent B (e.g. OpenAI Codex) ---
    # Agent B calls `brain_context_pack` and inherits exact Hard NML Wall, Open Obligation, LFL Dead End & Working Set!
    pack = _call_tool(
        mcp,
        "brain_context_pack",
        {"project_id": "repo_x", "thread_id": "thread_99", "query": "cache snapshot"},
    )
    assert pack["hard_nml_count"] == 1
    assert pack["open_obligation_count"] == 1
    assert pack["lfl_dead_end_count"] == 1
    assert "Never use global mutex lock" in pack["text"]
    assert "copy-on-write immutable snapshot swap" in pack["text"]
    assert "LFL Dead Ends" in pack["text"]

    # Read MCP resource `brain://goal/{goal_id}/state`
    res_contents = asyncio.run(mcp.read_resource(f"brain://goal/{gid}/state"))
    assert gid in str(res_contents)

    # Agent B submits deterministic witness & closes goal cleanly
    _call_tool(
        mcp,
        "plr_witness_submit",
        {
            "goal_id": gid,
            "obligation_id": oid,
            "witness_kind": "deterministic_test",
            "verdict": "verified",
            "confidence": 1.0,
            "confidence_basis": "deterministic_compute",
            "independence_group": "pytest_stress",
            "source_artifact_id": "run_100t",
            "payload": {"threads": 100, "torn_reads": 0},
            "actor": "codex",
        },
    )
    closed = _call_tool(mcp, "plr_goal_close", {"goal_id": gid, "actor": "codex"})
    assert closed["outcome"] == "verified_conclusion"
    assert closed["publishable"] is True


def test_local_http_and_sse_telemetry_and_cli(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    rt.memory.remember(scope="global", title="Test note", content_text="telemetry alive")

    srv = create_telemetry_server(rt, host="127.0.0.1", port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as r:
            health = json.loads(r.read().decode())
            assert health["ok"] is True

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=5) as r:
            st = json.loads(r.read().decode())
            assert st["memory_items"]["active"] == 1

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/events?stream=1&max_ticks=1", timeout=5) as r:
            sse = r.read().decode()
            assert "event: memory_written" in sse
    finally:
        srv.shutdown()
        srv.server_close()

    # CLI smoke test (`init`, `doctor`, `status --json`)
    runner = CliRunner()
    home_dir = tmp_path / "cli_home"
    r_init = runner.invoke(cli_app, ["init", "--home", str(home_dir), "--emit-skill"])
    assert r_init.exit_code == 0
    assert "lattice-brain" in r_init.stdout

    r_doc = runner.invoke(cli_app, ["doctor", "--config", str(home_dir / "config.yaml")], env={"LATTICE_BRAIN_DB": str(home_dir / "brain.db")})
    assert r_doc.exit_code == 0
    assert json.loads(r_doc.stdout)["ok"] is True

    # `install-skills` copies bundled `/lattice-brain` workflow skill cleanly
    skill_target = tmp_path / "skills" / "lattice-brain"
    r_skill = runner.invoke(cli_app, ["install-skills", "--target", str(skill_target)])
    assert r_skill.exit_code == 0
    assert (skill_target / "SKILL.md").exists()
    assert "/lattice-brain takeover" in (skill_target / "SKILL.md").read_text(encoding="utf-8")


def test_cross_thread_zero_id_takeover(tmp_path):
    """Agent B opening a brand-new thread recovers Agent A's active goal automatically via project_id."""
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    mcp = create_mcp_server(rt)

    compiled = _call_tool(
        mcp,
        "plr_goal_compile",
        {
            "project_id": "lease-bench",
            "thread_id": "model-a-thread-1",
            "title": "Crash-safe SQLite lease queue",
            "goal_text": "Implement atomic lease claim with fencing tokens",
            "binding_constraint": "engineering_representation",
            "minimal_floor": "Atomic UPDATE RETURNING claim",
            "cheapest_kill_test": "8-thread claim yields 0 double-claims",
            "obligations": [
                {
                    "ref": "o_claim",
                    "title": "Atomic claim and fencing token",
                    "satisfaction": {
                        "mode": "evidence",
                        "evidence": {"witness_kind": "deterministic_test", "min_confidence": 0.8},
                        "description": "pytest passes",
                    },
                    "falsification_condition": "double claim under concurrency",
                }
            ],
            "nml_walls": [
                {"severity": "hard", "statement": "Never use SELECT then UPDATE for claim", "match_tokens": ["SELECT then UPDATE"]}
            ],
        },
    )
    gid = compiled["goal_id"]

    # Agent B starts in a completely DIFFERENT thread_id ("new-t3-thread-99") without knowing gid or old thread_id!
    pack = _call_tool(
        mcp,
        "brain_context_pack",
        {
            "project_id": "lease-bench",
            "thread_id": "new-t3-thread-99",
            "query": "takeover open obligations",
        },
    )
    assert gid in pack["active_goal_ids"]
    assert pack["hard_nml_count"] == 1
    assert pack["open_obligation_count"] == 1
    assert "model-a-thread-1" in pack["text"]
    assert "Never use SELECT then UPDATE" in pack["text"]

    # Agent B refines the open obligation mid-flight via MCP `plr_obligation_refine` and checkpoints with custom `next_intervention`
    refined = _call_tool(
        mcp,
        "plr_obligation_refine",
        {
            "goal_id": gid,
            "parent_obligation_id": compiled["obligations"]["o_claim"],
            "reason": "Isolate fencing token monotonicity separately from claim atomicity",
            "obligations": [
                {
                    "ref": "o_fence_mono",
                    "title": "Fencing token increments strictly on every takeover",
                    "satisfaction": {
                        "mode": "evidence",
                        "evidence": {"witness_kind": "deterministic_test", "min_confidence": 0.8},
                        "description": "monotonicity test passes",
                    },
                    "falsification_condition": "stale fence accepted",
                }
            ],
        },
    )
    assert "o_fence_mono" in refined["obligations"]
    assert refined["goal_revision"] == 2

    chk = _call_tool(
        mcp,
        "plr_goal_close",
        {
            "goal_id": gid,
            "next_intervention": "Run 16-thread fencing takeover stress harness on o_fence_mono",
            "next_observable_result": "Zero stale-fence renewals across 1000 rounds",
        },
    )
    assert chk["outcome"] == "honest_incomplete_checkpoint"
    assert chk["next_intervention"]["intervention"] == "Run 16-thread fencing takeover stress harness on o_fence_mono"

    pack_c = _call_tool(
        mcp,
        "brain_context_pack",
        {"project_id": "lease-bench", "thread_id": "model-c-thread-100", "query": "fencing"},
    )
    assert gid in pack_c["active_goal_ids"]
    assert "Run 16-thread fencing takeover stress harness on o_fence_mono" in pack_c["text"]

