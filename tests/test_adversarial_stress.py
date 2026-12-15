"""Pass-2 Adversarial Stress Suite (`total_verification_second-pass-stress-test.md`).

Actively attacks branch caps, replay determinism, witness integrity, freshness,
scope isolation, PML pollution, BOSS DAG ordering, concurrent WAL writes,
portal edge cases, and malformed/injection/path-traversal inputs.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from braind.boss.controller import BossController, BossRoleResult, TaskEnvelope
from braind.boss.providers import ModelMessage, ModelResponse
from braind.constants import MAX_ACTIVE_BRANCHES_PER_GOAL, MAX_BRANCH_DEPTH
from braind.db.vectors import local_hash_embedding
from braind.memory.store import MemoryError
from braind.plr.coherence_anchor import AnchorClaim, AnchorEdge, run_coherence_anchor
from braind.plr.engine import PLRError
from braind.plr.models import (
    BranchScoreComponents,
    BranchStepInput,
    EvidenceRequirement,
    GoalCompileInput,
    ObligationEdgeInput,
    ObligationInput,
    SatisfactionSpec,
    WitnessSubmitInput,
)
from braind.portals.engine import (
    EndpointSpec,
    PortalCheckInput,
    PortalSupportInput,
    PortalTransportInput,
    characterize_fiber_svd,
)
from braind.runtime import BrainRuntime


def _ev(kind: str = "deterministic_test", *, min_indep: int = 1, max_age: int | None = None) -> SatisfactionSpec:
    return SatisfactionSpec(
        mode="evidence",
        evidence=EvidenceRequirement(
            witness_kind=kind,
            min_validated=min_indep,
            min_confidence=0.80,
            require_independent_groups=min_indep,
            freshness_max_age_seconds=max_age,
        ),
        description="stress requirement",
    )


# 1. BRANCH EXPLOSION
def test_stress_branch_explosion_and_depth_cap(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    g = rt.plr.compile_goal(
        GoalCompileInput(
            project_id="stress",
            thread_id="t1",
            title="Explosion test",
            goal_text="Stress branch bounds",
            binding_constraint="engineering_representation",
            minimal_floor="One branch",
            cheapest_kill_test="Hit cap",
            obligations=[
                ObligationInput(ref="o1", title="Survive fanout", satisfaction=_ev(), falsification_condition="unbounded growth")
            ],
        )
    )
    gid, oid = g["goal_id"], g["obligations"]["o1"]

    # Depth cap: chain to MAX_BRANCH_DEPTH succeeds; MAX_BRANCH_DEPTH + 1 raises BRANCH_DEPTH_CAP
    parent = None
    for d in range(MAX_BRANCH_DEPTH + 1):
        res = rt.plr.step_branch(
            BranchStepInput(
                goal_id=gid,
                obligation_id=oid,
                parent_branch_id=parent,
                operator="FORWARD",
                hypothesis=f"Unique depth chain step {d} token_{d}",
                # Non-dominating scores so each stays in PML
                scores=BranchScoreComponents(coherence=0.5, invariant_support=0.5, explanatory_gain=0.5, cost=0.2),
            )
        )
        assert res["accepted"] is True
        parent = res["branch_id"]

    with pytest.raises(PLRError) as exc_depth:
        rt.plr.step_branch(
            BranchStepInput(
                goal_id=gid,
                obligation_id=oid,
                parent_branch_id=parent,
                operator="FORWARD",
                hypothesis="Exceeds max depth cap token_overflow",
            )
        )
    assert exc_depth.value.code == "BRANCH_DEPTH_CAP"

    # Active branch cap: cannot exceed MAX_ACTIVE_BRANCHES_PER_GOAL
    hit_cap = False
    for i in range(MAX_ACTIVE_BRANCHES_PER_GOAL + 10):
        try:
            rt.plr.step_branch(
                BranchStepInput(
                    goal_id=gid,
                    obligation_id=oid,
                    operator="INVERSE",
                    hypothesis=f"Wide fanout distinct branch alpha_{i}",
                    scores=BranchScoreComponents(coherence=0.5, invariant_support=0.5, explanatory_gain=0.5, cost=0.2),
                )
            )
        except PLRError as exc:
            assert exc.code == "ACTIVE_BRANCH_CAP"
            hit_cap = True
            break
    assert hit_cap is True


# 2. REPLAY DETERMINISM
def test_stress_replay_determinism_100pct():
    scores = BranchScoreComponents(coherence=0.83, invariant_support=0.71, novelty=0.4, cost=0.22, contradiction_risk=0.11)
    sbs = {scores.compute_sb(soft_nml_penalty=0.25) for _ in range(20)}
    assert len(sbs) == 1

    vecs = [local_hash_embedding("Deterministic SQLite WAL hybrid recall test", dim=128).tobytes() for _ in range(20)]
    assert len(set(vecs)) == 1

    fiber = [[float(i), 2.0 * i + 0.05, -0.3 * i] for i in range(1, 9)]
    geoms = {json.dumps(characterize_fiber_svd(fiber, endpoint_rank_max=1), sort_keys=True) for _ in range(20)}
    assert len(geoms) == 1

    claims = [
        AnchorClaim(id="a", text="Line 12 failed", grounding_tier="explicit_user", domain="code", constraint_tags=frozenset({"x"})),
        AnchorClaim(id="b", text="Line 12 failed on null", grounding_tier="observation", domain="code", constraint_tags=frozenset({"x"})),
    ]
    anchor_runs = {
        (r.seed_id, tuple(r.grounded_ids), tuple(r.demoted_ids))
        for r in (run_coherence_anchor(claims, [AnchorEdge("a", "b")], force=True) for _ in range(20))
    }
    assert len(anchor_runs) == 1


# 3. WITNESS INTEGRITY & STALE WITNESS ATTACK
def test_stress_witness_independence_group_and_freshness(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    g = rt.plr.compile_goal(
        GoalCompileInput(
            project_id="w",
            thread_id="t",
            title="Witness integrity",
            goal_text="Require 2 independent fresh witnesses",
            binding_constraint="missing_knowledge",
            minimal_floor="Two checks",
            cheapest_kill_test="Same group fails",
            obligations=[
                ObligationInput(
                    ref="o1",
                    title="Corroborated fresh check",
                    satisfaction=_ev(kind="support", min_indep=2, max_age=60),
                    falsification_condition="only 1 group or stale",
                )
            ],
        )
    )
    gid, oid = g["goal_id"], g["obligations"]["o1"]

    # 3 witnesses all in the SAME independence_group MUST NOT satisfy min_indep=2
    for i in range(3):
        w = rt.plr.submit_witness(
            WitnessSubmitInput(
                goal_id=gid,
                obligation_id=oid,
                witness_kind="support",
                verdict="verified",
                confidence=0.95,
                confidence_basis="self_consistency",
                independence_group="same_tool",
                source_artifact_id=f"art_{i}",
                payload={"i": i},
            )
        )
    assert w["obligation_status"] != "discharged"

    # Backdate those witnesses by 2 hours to make them STALE (> max_age=60s)
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    with rt.store.transaction() as conn:
        conn.execute("UPDATE witnesses SET created_at = ? WHERE obligation_id = ?", (old_ts, oid))

    # Now add ONE fresh witness from a 2nd group: because group 1 is STALE, total fresh groups == 1 < 2 -> MUST NOT discharge!
    w_fresh = rt.plr.submit_witness(
        WitnessSubmitInput(
            goal_id=gid,
            obligation_id=oid,
            witness_kind="support",
            verdict="verified",
            confidence=0.95,
            confidence_basis="self_consistency",
            independence_group="second_independent_tool",
            source_artifact_id="art_fresh",
            payload={"fresh": True},
        )
    )
    assert w_fresh["obligation_status"] != "discharged", "GAP-A: stale witness was counted as current!"


# 4 & 6. SCOPE ISOLATION, MEMORY BLOAT & EXPIRED RESTORE REJECTION
def test_stress_memory_scope_isolation_and_expired_restore(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")

    rt.memory.remember(scope="project", project_id="secret_proj", title="Secret key policy", content_text="AlphaSecretToken999")
    rt.memory.remember(scope="user", user_id="alice", title="Alice preference", content_text="AlphaSecretToken999")
    m_other = rt.memory.remember(scope="project", project_id="public_proj", title="Public doc", content_text="Ordinary info")

    # Recalling as public_proj + bob MUST NOT leak secret_proj or alice!
    res = rt.memory.recall(query="AlphaSecretToken999", project_id="public_proj", user_id="bob")
    assert res["items"] == []

    # Expired restore (>30 days) MUST raise RESTORE_WINDOW_EXPIRED
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rt.memory.forget(m_other["memory_id"], now_dt=t0)
    with pytest.raises(MemoryError) as exc:
        rt.memory.restore(m_other["memory_id"], now_dt=t0 + timedelta(days=31))
    assert exc.value.code == "RESTORE_WINDOW_EXPIRED"


# 7. BOSS DAG EXECUTION ORDER ATTACK (probes GAP-B!)
def test_stress_boss_dag_topological_execution_order(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    # Deliberately declare `deploy` BEFORE `build`, where `deploy` REQUIRES `build`!
    g = rt.plr.compile_goal(
        GoalCompileInput(
            project_id="dag",
            thread_id="t1",
            title="Ordered deploy",
            goal_text="Build before deploy",
            binding_constraint="engineering_representation",
            minimal_floor="Build artifact",
            cheapest_kill_test="Build fails",
            obligations=[
                ObligationInput(
                    ref="deploy",
                    title="Deploy binary",
                    satisfaction=_ev(kind="critic_review"),
                    falsification_condition="deployed broken binary",
                ),
                ObligationInput(
                    ref="build",
                    title="Build binary",
                    satisfaction=_ev(kind="critic_review"),
                    falsification_condition="compile error",
                ),
            ],
            edges=[ObligationEdgeInput(from_ref="deploy", to_ref="build", edge_kind="requires")],
        )
    )
    executed_order: list[str] = []

    class OrderWorker:
        family = "anthropic"
        name = "w"

        def execute(self, env: TaskEnvelope) -> BossRoleResult:
            executed_order.append(env.obligation_title)
            return BossRoleResult("worker", "w", "anthropic", f"Completed {env.obligation_title}")

    class PassCritic:
        family = "openai"
        name = "c"
        default_model = "m"

        def complete(self, messages: list[ModelMessage], **kwargs: Any) -> ModelResponse:
            return ModelResponse("c", "openai", "m", json.dumps({"verdict": "verified", "confidence": 0.9, "reason": "ok"}))

    ctrl = BossController(rt, worker=OrderWorker(), critic=PassCritic())
    ctrl.run_goal(g["goal_id"])
    assert executed_order == ["Build binary", "Deploy binary"], f"GAP-B: ran out of DAG order: {executed_order}"


# 8. CONCURRENT MULTI-AGENT SQLITE WAL STRESS
def test_stress_concurrent_sqlite_wal_writes(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    errors: list[Exception] = []

    def _worker(idx: int) -> None:
        try:
            for j in range(10):
                rt.memory.remember(
                    scope="project",
                    project_id="concurrent",
                    title=f"Worker {idx} item {j}",
                    content_text=f"Concurrent WAL write payload {idx}-{j}",
                )
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == [], f"Concurrent WAL failures: {errors}"
    assert rt.store.summary_counts()["memory_items"]["active"] == 80


# 9 & 10. ADVERSARIAL PORTALS, SQL INJECTION & PATH TRAVERSAL
def test_stress_adversarial_inputs_nan_injection_and_path_traversal(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")

    # NaN / Inf embeddings in SVD MUST fail cleanly (never crash or accept)
    nan_geom = characterize_fiber_svd([[1.0, float("nan")], [2.0, 3.0]])
    assert nan_geom["delta"] < 0 and nan_geom["i_re"] == 0.0

    # Formal hallucination in portal_check rejected
    ep_a = EndpointSpec(name="cache", domain="sys", elements=["k", "v"], constraint_tags=["bounded"], scope="mem")
    ep_b = EndpointSpec(name="shelf", domain="lib", elements=["idx", "book"], constraint_tags=["bounded"], scope="phys")
    hall = rt.portals.check_and_record(
        PortalCheckInput(
            project_id="adv",
            thread_id="t1",
            endpoint_a=ep_a,
            endpoint_b=ep_b,
            relation_kind="equivalence",
            direction="bidirectional",
            element_map={"k": "idx", "v": "book"},
            explanatory_basis="structural",
            novel_prediction="Bounded slots evict oldest entries predictably",
            informal_grounding="cache keys map to shelf index slots",
            formal_expression="symplectic_cohomology_functor_sheaf_laplacian_chern_class_operator",
            supports=[
                PortalSupportInput(independence_group=f"g{i}", source_artifact_id=f"s{i}", summary=f"sup_{i}")
                for i in range(6)
            ],
        )
    )
    assert hall["portal_status"] == "rejected"
    assert hall["parity_ok"] is False

    # SQL injection payload in memory + FTS5 recall MUST NOT corrupt DB
    inj = "'; DROP TABLE goals; --"
    m = rt.memory.remember(scope="global", title=inj, content_text=f"Payload with {inj}")
    r = rt.memory.recall(query=inj)
    assert any(i["memory_id"] == m["memory_id"] for i in r["items"])

    # Path traversal in WorkingSetManager MUST stay inside working_set root
    ws_res = rt.working_set.write_entry(
        scope="project",
        scope_id="../../../etc/evil",
        filename="MEMORY.md",
        entry="Should stay safely sandboxed inside working-set root",
    )
    assert str(rt.working_set.root) in ws_res["path"]
    assert ".." not in ws_res["path"]
