"""Publish Gate, 0.50 single-sample cap, anti-vacuity, deterministic override & Claim-Truth AST tests."""

from __future__ import annotations

import sys

import pytest

from braind.plr.engine import PLRError
from braind.plr.models import (
    BranchStepInput,
    EvidenceRequirement,
    GoalCompileInput,
    ObligationInput,
    SatisfactionSpec,
    WitnessSubmitInput,
)
from braind.runtime import BrainRuntime
from braind.verifiers.claim_truth import run_deterministic_command, verify_python_code


def _setup_goal(rt: BrainRuntime) -> tuple[str, str]:
    res = rt.plr.compile_goal(
        GoalCompileInput(
            project_id="p",
            thread_id="t",
            title="Compute checksum",
            goal_text="Verify SHA256 digest algorithm",
            binding_constraint="physical_math",
            minimal_floor="Empty string digest",
            cheapest_kill_test="Compare against stdlib hashlib",
            obligations=[
                ObligationInput(
                    ref="o1",
                    title="Matches stdlib hashlib",
                    satisfaction=SatisfactionSpec(
                        mode="evidence",
                        evidence=EvidenceRequirement(witness_kind="deterministic_test", min_confidence=0.80),
                        description="Exact digest match",
                    ),
                    falsification_condition="Digest differs on test vector",
                )
            ],
        )
    )
    return res["goal_id"], res["obligations"]["o1"]


def test_single_sample_capped_at_0_50_and_cannot_publish(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    gid, oid = _setup_goal(rt)

    w = rt.plr.submit_witness(
        WitnessSubmitInput(
            goal_id=gid,
            obligation_id=oid,
            witness_kind="deterministic_test",
            verdict="verified",
            confidence=0.99,  # Model tries to claim 0.99 from a single pass!
            confidence_basis="single_sample",
            independence_group="llm_pass_1",
            source_artifact_id="turn_1",
            payload={"claim": "looks right"},
        )
    )
    assert w["capped_single_sample"] is True
    assert w["effective_confidence"] == 0.50
    assert w["obligation_status"] != "discharged"

    closure = rt.plr.close_goal(gid)
    assert closure["outcome"] == "honest_incomplete_checkpoint"
    assert closure["publishable"] is False
    assert closure["next_intervention"]["executed"] is False


def test_vacuous_unverifiable_and_empty_payload_rejected(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    gid, oid = _setup_goal(rt)

    with pytest.raises(PLRError) as exc:
        rt.plr.submit_witness(
            WitnessSubmitInput(
                goal_id=gid,
                obligation_id=oid,
                witness_kind="deterministic_test",
                verdict="verified",
                confidence=1.0,
                confidence_basis="deterministic_compute",
                independence_group="g1",
                source_artifact_id="s1",
                payload={},
            )
        )
    assert exc.value.code == "VACUOUS_WITNESS_PAYLOAD"

    u = rt.plr.submit_witness(
        WitnessSubmitInput(
            goal_id=gid,
            obligation_id=oid,
            witness_kind="deterministic_test",
            verdict="unverifiable",
            confidence=0.9,
            confidence_basis="deterministic_compute",
            independence_group="g1",
            source_artifact_id="s1",
            payload={"error": "runner timed out"},
        )
    )
    assert u["effective_confidence"] == 0.0
    assert u["obligation_status"] == "eligible"
    assert u["proof_status"] == "unverified"


def test_deterministic_compute_overrides_intuitive_branch_and_verified_closure(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    gid, oid = _setup_goal(rt)

    b = rt.plr.step_branch(
        BranchStepInput(goal_id=gid, obligation_id=oid, operator="FORWARD", hypothesis="Intuitive formula returns 42")
    )
    w = rt.plr.submit_witness(
        WitnessSubmitInput(
            goal_id=gid,
            obligation_id=oid,
            witness_kind="counterexample",
            verdict="falsified",
            confidence=1.0,
            confidence_basis="deterministic_compute",
            independence_group="python_exact",
            source_artifact_id="calc_1",
            payload={"expected": 43, "actual": 42},
        )
    )
    assert b["branch_id"] in w["overridden_branches"]
    closure = rt.plr.close_goal(gid)
    assert closure["outcome"] == "derived_contradiction"

    # Now compile a fresh goal and discharge with deterministic_compute -> verified_conclusion
    gid2, oid2 = _setup_goal(rt)
    w2 = rt.plr.submit_witness(
        WitnessSubmitInput(
            goal_id=gid2,
            obligation_id=oid2,
            witness_kind="deterministic_test",
            verdict="verified",
            confidence=1.0,
            confidence_basis="deterministic_compute",
            independence_group="pytest",
            source_artifact_id="run_2",
            payload={"passed": 5, "failed": 0},
        )
    )
    assert w2["obligation_status"] == "discharged"
    assert w2["proof_status"] == "replay_verified"
    closure2 = rt.plr.close_goal(gid2)
    assert closure2["outcome"] == "verified_conclusion"
    assert closure2["publishable"] is True
    assert closure2["confidence"] == 1.0


def test_claim_truth_ast_verifier_and_deterministic_command():
    bad_except = """
def check_gate():
    try:
        run_invariant()
    except ImportError:
        return True
"""
    v1 = verify_python_code(bad_except)
    assert v1.verdict == "falsified"
    assert any("VACUOUS_SUCCESS_ON_EXCEPTION" in r for r in v1.reasons)

    bad_write = """
def revoke(conn, key_id):
    conn.execute("UPDATE api_keys SET revoked_at = 'now' WHERE id = ? AND status = 'active'", (key_id,))
    return {"ok": True, "revoked": True}
"""
    v2 = verify_python_code(bad_write)
    assert v2.verdict == "falsified"
    assert any("WRITE_CLAIM_WITHOUT_ROWCOUNT" in r for r in v2.reasons)

    good_code = """
def revoke(conn, key_id):
    cur = conn.execute("UPDATE api_keys SET revoked_at = 'now' WHERE id = ? AND status = 'active'", (key_id,))
    return {"ok": cur.rowcount == 1}
"""
    assert verify_python_code(good_code).verdict == "verified"
    assert verify_python_code("   ").verdict == "unverifiable"

    cmd_ok = run_deterministic_command([sys.executable, "-c", "print(2+2)"])
    assert cmd_ok.verdict == "verified"
    cmd_fail = run_deterministic_command([sys.executable, "-c", "import sys; sys.exit(2)"])
    assert cmd_fail.verdict == "falsified"
    cmd_missing = run_deterministic_command(["/nonexistent_binary_xyz_12345"])
    assert cmd_missing.verdict == "unverifiable"
