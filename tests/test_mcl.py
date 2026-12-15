"""MCL-Lite tests: guards, Policy Lattice learning, failure observations, reflection steering,
live 1.0.0->1.2.0 SQLite migration, BOSS-Lite integration, MCP tools, and /api/mcl HTTP endpoint.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import urllib.request
from typing import Any

import pytest

from braind.boss.controller import BossController, BossRoleResult, TaskEnvelope
from braind.boss.providers import ModelMessage, ModelResponse
from braind.constants import MCL_MIN_SAMPLE
from braind.mcp_server.server import create_mcp_server
from braind.observability.http_server import create_telemetry_server
from braind.plr.mcl import (
    BossControlEnvelope,
    MCLError,
    MetaControlState,
    apply_guards,
    build_policy_state_signature,
    compute_meta_action_utility,
)
from braind.plr.models import (
    BranchScoreComponents,
    BranchStepInput,
    EvidenceRequirement,
    GoalCompileInput,
    NMLWallInput,
    ObligationInput,
    SatisfactionSpec,
    WitnessSubmitInput,
)
from braind.runtime import BrainRuntime


def _compile_sample_goal(rt: BrainRuntime, project_id: str = "mcl_proj", thread_id: str = "t1") -> tuple[str, str]:
    res = rt.plr.compile_goal(
        GoalCompileInput(
            project_id=project_id,
            thread_id=thread_id,
            title="Prove bounded drift invariant",
            goal_text="Establish deterministic bound without cyclic dependencies",
            binding_constraint="physical_math",
            minimal_floor="Single counterexample check",
            cheapest_kill_test="Run randomized boundary probe",
            obligations=[
                ObligationInput(
                    ref="o1",
                    title="Verify invariant on boundary regime",
                    satisfaction=SatisfactionSpec(
                        mode="evidence",
                        evidence=EvidenceRequirement(witness_kind="deterministic_test", min_confidence=0.80),
                        description="Deterministic boundary check passes",
                    ),
                    falsification_condition="Boundary violates invariant",
                )
            ],
            nml_walls=[
                NMLWallInput(severity="hard", statement="Never use unguarded eval()", match_tokens=["eval("]),
            ],
        )
    )
    return res["goal_id"], res["obligations"]["o1"]


def _call_mcp(mcp, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    raw = asyncio.run(mcp.call_tool(tool_name, args))
    blocks = raw[0] if isinstance(raw, tuple) else raw
    text = blocks[0].text if hasattr(blocks[0], "text") else str(blocks[0])
    return json.loads(text)


def test_apply_guards_never_widens_and_fails_closed():
    base = MetaControlState(goal_id="g1", completeness_score=0.4)

    # Unknown-only allowed_actions MUST fail closed to ['defer'] (never widen to ALL_ACTIONS)
    legal, diag = apply_guards(base, BossControlEnvelope(allowed_actions=["bogus_action"]))
    assert legal == ["defer"]
    assert diag["fail_closed"] is True
    assert diag["dropped_unknown_allowed_actions"] == ["bogus_action"]

    # Closed goal restricts strictly to ['stop']
    closed_state = MetaControlState(goal_id="g1", completeness_score=1.0, goal_status="closed")
    legal_closed, diag_closed = apply_guards(closed_state, BossControlEnvelope())
    assert legal_closed == ["stop"]
    assert "branch_or_goal_closed_stop_only" in diag_closed["applied_restrictions"]

    # Replay + closure + fork + coherence drift restrictions all remove forbidden actions
    drifting = MetaControlState(
        goal_id="g1",
        completeness_score=0.5,
        replay_verified=False,
        coherence_drift=0.90,
    )
    legal_strict, diag_strict = apply_guards(
        drifting,
        BossControlEnvelope(
            allowed_actions=["continue_expand", "promote", "fork", "pivot_counterexample"],
            require_replay_before_promote=True,
            require_closure_before_promote=True,
            forbid_fork=True,
        ),
    )
    assert "promote" not in legal_strict
    assert "fork" not in legal_strict
    assert legal_strict == ["continue_expand", "pivot_counterexample"]
    assert "forbid_fork" in diag_strict["applied_restrictions"]


def test_policy_lattice_learns_above_min_sample_threshold(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    gid, _ = _compile_sample_goal(rt)

    # Cold start (< MCL_MIN_SAMPLE) uses rules prior
    cold = rt.mcl.recommend_action(gid)
    assert cold["policy_source"] == "cold_start_rules"
    assert cold["recommended_action"] == "continue_expand"
    sig = cold["state_signature"]

    # Record MCL_MIN_SAMPLE high-utility successes for `retrieve_more_memory` in this exact state_signature
    for i in range(MCL_MIN_SAMPLE):
        rt.mcl.record_decision(
            goal_id=gid,
            state_signature=sig,
            chosen_action="retrieve_more_memory",
            completeness_before=0.0,
            completeness_after=0.6,
            contradiction_before=1,
            contradiction_after=0,
            checkpoint_created=True,
            outcome_label="success",
            metadata={"iter": i},
        )
    # Record MCL_MIN_SAMPLE failures for `continue_expand` in this exact state_signature
    for i in range(MCL_MIN_SAMPLE):
        rt.mcl.record_decision(
            goal_id=gid,
            state_signature=sig,
            chosen_action="continue_expand",
            completeness_before=0.0,
            completeness_after=0.0,
            outcome_label="failure",
            metadata={"iter": i},
        )

    # A fresh goal in the same cold state (`last_action=unknown`) hits `local_signature` directly
    gid2, _ = _compile_sample_goal(rt, project_id="mcl_proj_2", thread_id="t2")
    learned_local = rt.mcl.recommend_action(gid2)
    assert learned_local["policy_source"] == "local_signature"
    assert learned_local["recommended_action"] == "retrieve_more_memory"

    # The original goal (now `last_action=continue_expand`) falls back cleanly to `global_telemetry`
    learned_global = rt.mcl.recommend_action(gid)
    assert learned_global["policy_source"] == "global_telemetry"
    assert learned_global["recommended_action"] == "retrieve_more_memory"

    edges = rt.mcl.load_policy_edges(state_signature=sig)
    assert len(edges) == 2
    assert compute_meta_action_utility(0.6, 1.0, 0.0, 0.0, 1.0, 0.0) > 1.5


def test_reflect_and_steer_updates_next_hypothesis_away_from_stagnant_operator(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    gid, oid = _compile_sample_goal(rt)

    # Simulate 2 failed FORWARD branches (entering LFL dead ends) + 1 weak single-sample witness
    for idx in range(2):
        rt.plr.step_branch(
            BranchStepInput(
                goal_id=gid,
                obligation_id=oid,
                operator="FORWARD",
                hypothesis=f"Naive forward extrapolation #{idx}",
                mark_dead_end=True,
                dead_end_reason="TOCTOU_RACE: unsynchronized read before write",
                rationale="Tried direct forward step",
                scores=BranchScoreComponents(coherence=0.5),
            )
        )
    rt.plr.submit_witness(
        WitnessSubmitInput(
            goal_id=gid,
            obligation_id=oid,
            witness_kind="deterministic_test",
            verdict="verified",
            confidence=0.95,
            confidence_basis="single_sample",  # capped at 0.50 -> stalled below 0.80!
            independence_group="guess",
            source_artifact_id="s1",
            payload={"guess": True},
        )
    )

    directive = rt.mcl.reflect_and_steer(gid, record_event=True, actor="test_mcl")
    assert "FORWARD" in directive["deprioritized_operators"]
    assert "FORWARD" not in directive["preferred_operators"]
    assert any(op in directive["preferred_operators"] for op in ("CONTRAPOSITIVE", "CONSTRAINT", "COMPUTE"))
    assert directive["recommended_action"] == "pivot_counterexample"
    assert len(directive["avoid_patterns"]) == 2
    assert any("stalled below 0.80" in p for p in directive["observed_patterns"])
    assert "Shift next hypothesis generation to operators:" in directive["next_hypothesis_guidance"]

    # Confirm `brain_context_pack` surfaces MCL steering automatically for the next turn
    pack = rt.build_context_pack(project_id="mcl_proj", thread_id="t1", query="next hypothesis")
    assert "MCL Meta-Control Steering" in pack["text"]
    assert pack["mcl_guidance"]

    # Confirm `mcl_reflection_steered` event landed in append-only `run_events`
    events = rt.store.list_events(goal_id=gid)
    assert any(e["event_type"] == "mcl_reflection_steered" for e in events)


def test_failure_observations_grouping_isolation_and_no_raw_text_leak(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    gid1, oid1 = _compile_sample_goal(rt, project_id="p1", thread_id="t1")
    gid2, oid2 = _compile_sample_goal(rt, project_id="p2", thread_id="t2")

    secret_raw = "SECRET_PROMPT_PAYLOAD_DO_NOT_LEAK_999"
    for i in range(10):
        rt.plr.step_branch(
            BranchStepInput(
                goal_id=gid1,
                obligation_id=oid1,
                operator="FORWARD",
                hypothesis=f"Try {i} with {secret_raw}",
                mark_dead_end=True,
                dead_end_reason=f"SQL_LOCK_TIMEOUT: raw detail {secret_raw} #{i}",
                scores=BranchScoreComponents(coherence=0.4),
            )
        )
    # Put a separate failure on goal 2 to prove strict goal isolation
    rt.plr.step_branch(
        BranchStepInput(
            goal_id=gid2,
            obligation_id=oid2,
            operator="INVERSE",
            hypothesis="Other goal failure",
            mark_dead_end=True,
            dead_end_reason="OTHER_GOAL_ERR: isolated",
            scores=BranchScoreComponents(coherence=0.4),
        )
    )

    obs = rt.mcl.failure_observations(gid1, limit=9)
    assert obs["has_more"] is True
    assert obs["sampled_failure_count"] == 9
    assert len(obs["groups"]) == 1
    grp = obs["groups"][0]
    assert grp["signature"] == "lfl_branch:sql_lock_timeout"
    assert grp["occurrences_in_sample"] == 9
    assert len(grp["refs"]) == 8  # capped at max 8 refs
    assert grp["diagnosis_status"] == "unclassified"
    # Zero raw rejected text exported & zero leakage from gid2
    serialized = json.dumps(obs)
    assert secret_raw not in serialized
    assert "other_goal_err" not in serialized


def test_live_v100_to_v120_migration_preserves_rows_and_seq(tmp_path):
    """Opening an existing v1.0.0 SQLite DB upgrades `run_events` & adds `mcl_telemetry` with zero data loss."""
    db_path = tmp_path / "legacy_v100.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
    conn.execute("INSERT INTO schema_migrations VALUES ('1.0.0', '2026-12-01T00:00:00+00:00')")
    # Legacy v1.0.0 run_events CHECK without mcl_decision_recorded / mcl_reflection_steered
    conn.execute(
        """
        CREATE TABLE run_events (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL UNIQUE,
            project_id TEXT NOT NULL,
            thread_id TEXT NOT NULL,
            goal_id TEXT,
            event_type TEXT NOT NULL CHECK (event_type IN ('goal_compiled', 'memory_written')),
            actor TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO run_events(seq, event_id, project_id, thread_id, goal_id, event_type, actor, payload_json, created_at) "
        "VALUES (42, 'evt_legacy_1', 'proj', 't1', NULL, 'memory_written', 'user', '{\"k\":1}', '2026-12-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()

    # Re-open through BrainRuntime -> triggers idempotent v1.2.0 migration
    rt = BrainRuntime.for_paths(db_path, tmp_path / "ws")
    gid, _ = _compile_sample_goal(rt)
    rt.mcl.reflect_and_steer(gid, record_event=True)
    rt.mcl.record_decision(
        goal_id=gid,
        chosen_action="continue_expand",
        completeness_before=0.0,
        completeness_after=0.5,
        outcome_label="success",
    )

    with rt.store.readonly() as c:
        legacy_row = c.execute("SELECT seq, event_id FROM run_events WHERE event_id = 'evt_legacy_1'").fetchone()
        assert legacy_row is not None
        assert legacy_row["seq"] == 42
        mcl_events = [
            r["event_type"]
            for r in c.execute("SELECT event_type FROM run_events WHERE event_type LIKE 'mcl_%'").fetchall()
        ]
        assert "mcl_reflection_steered" in mcl_events
        assert "mcl_decision_recorded" in mcl_events


def test_boss_mcp_and_http_mcl_integration(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    compiled = rt.plr.compile_goal(
        GoalCompileInput(
            project_id="mcl_boss",
            thread_id="t1",
            title="Safe guarded update with MCL steering",
            goal_text="Check rowcount before returning ok",
            binding_constraint="engineering_representation",
            minimal_floor="Rowcount check",
            cheapest_kill_test="Zero-row update returns False",
            obligations=[
                ObligationInput(
                    ref="o1",
                    title="Guarded SQL update checks rowcount",
                    satisfaction=SatisfactionSpec(
                        mode="evidence",
                        evidence=EvidenceRequirement(witness_kind="critic_review", min_confidence=0.80),
                        description="Passes claim_truth_lint and cross-family critic",
                    ),
                    falsification_condition="Returns True when 0 rows updated",
                )
            ],
            nml_walls=[
                NMLWallInput(severity="hard", statement="Never use unguarded eval()", match_tokens=["eval("]),
            ],
        )
    )
    gid = compiled["goal_id"]

    # BOSS-Lite automatically injects MCL steering on repair attempt 2 and records MCL telemetry
    bad_code = "def f(conn):\n    conn.execute(\"UPDATE t SET status='x' WHERE status='y'\")\n    return True\n"
    good_code = "def f(conn):\n    cur = conn.execute(\"UPDATE t SET status='x' WHERE status='y'\")\n    return cur.rowcount == 1\n"

    class SteeringWorker:
        family = "anthropic"
        name = "w"

        def __init__(self) -> None:
            self.envelopes: list[TaskEnvelope] = []
            self.outputs = [("Attempt 1 unchecked", bad_code), ("Attempt 2 checked", good_code)]

        def execute(self, env: TaskEnvelope) -> BossRoleResult:
            self.envelopes.append(env)
            txt, code = self.outputs.pop(0)
            return BossRoleResult("worker", "w", "anthropic", txt, code_artifact=code)

    class PassCritic:
        family = "openai"
        name = "c"
        default_model = "m"

        def complete(self, messages: list[ModelMessage], **kwargs: Any) -> ModelResponse:
            return ModelResponse("c", "openai", "m", json.dumps({"verdict": "verified", "confidence": 0.9, "reason": "ok"}))

    worker = SteeringWorker()
    ctrl = BossController(rt, worker=worker, critic=PassCritic(), max_repairs_per_obligation=2)
    res = ctrl.run_goal(gid)
    assert res["closure"]["outcome"] == "verified_conclusion"
    # Attempt 2 received live MCL steering + non-FORWARD preferred operator
    assert len(worker.envelopes) == 2
    assert worker.envelopes[1].mcl_guidance
    assert "FORWARD" not in worker.envelopes[1].mcl_preferred_operators
    # Telemetry recorded automatically into mcl_telemetry
    summary = rt.store.summary_counts()
    assert summary["mcl_decisions"].get("success", 0) >= 1

    # Verify all 4 MCP tools & `/api/mcl` HTTP endpoint
    mcp = create_mcp_server(rt)
    rec = _call_mcp(mcp, "mcl_recommend_action", {"goal_id": gid})
    assert rec["recommended_action"] == "stop"  # goal is now closed!
    steer = _call_mcp(mcp, "mcl_reflect_and_steer", {"goal_id": gid, "record_event": False})
    assert steer["recommended_action"] == "stop"
    obs = _call_mcp(mcp, "mcl_failure_observations", {"goal_id": gid})
    assert obs["goal_id"] == gid
    rec_dec = _call_mcp(
        mcp,
        "mcl_record_decision",
        {
            "goal_id": gid,
            "chosen_action": "stop",
            "completeness_before": 1.0,
            "completeness_after": 1.0,
            "branch_stopped_after": True,
            "outcome_label": "success",
        },
    )
    assert rec_dec["decision_id"].startswith("mcl_")

    srv = create_telemetry_server(rt, host="127.0.0.1", port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/mcl?goal_id={gid}", timeout=5) as r:
            body = json.loads(r.read().decode())
            assert body["goal_id"] == gid
            assert body["recommended_action"] == "stop"
    finally:
        srv.shutdown()
        srv.server_close()

    with pytest.raises(MCLError) as exc:
        rt.mcl.record_decision(
            goal_id=gid,
            chosen_action="not_a_real_action",
            completeness_before=0.0,
            completeness_after=0.0,
        )
    assert exc.value.code == "INVALID_MCL_ACTION"
