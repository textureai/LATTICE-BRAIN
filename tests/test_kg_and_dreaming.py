"""Bi-Temporal KG verbatim span grounding, temporal slicing, contradictions & Idle Dreaming-Lite tests."""

from __future__ import annotations

import pytest

from braind.memory.kg import KGError
from braind.plr.models import (
    EvidenceRequirement,
    GoalCompileInput,
    ObligationInput,
    SatisfactionSpec,
    WitnessSubmitInput,
)
from braind.runtime import BrainRuntime


def test_kg_drops_ungrounded_excerpt_and_detects_bitemporal_contradiction(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")

    # NEGATIVE CONTROL: excerpt not verbatim in source_text -> EVIDENCE_SPAN_MISMATCH
    with pytest.raises(KGError) as exc:
        rt.kg.upsert_fact(
            project_id="p1",
            thread_id="t1",
            from_entity="braind",
            from_type="service",
            predicate="uses_database",
            to_entity="Postgres",
            to_type="database",
            source_text="braind uses SQLite WAL for local zero-infra storage.",
            source_excerpt="braind uses Postgres",
        )
    assert exc.value.code == "EVIDENCE_SPAN_MISMATCH"

    # Non-overlapping historical intervals coexist cleanly
    e1 = rt.kg.upsert_fact(
        project_id="p1",
        thread_id="t1",
        from_entity="router",
        from_type="service",
        predicate="default_model",
        to_entity="model_v1",
        to_type="model",
        source_text="In Q1 2026, router default_model was model_v1.",
        source_excerpt="router default_model was model_v1",
        valid_time_start="2026-01-01T00:00:00+00:00",
        valid_time_end="2026-06-01T00:00:00+00:00",
        is_functional=True,
    )
    assert e1["truth_status"] == "active"

    e2 = rt.kg.upsert_fact(
        project_id="p1",
        thread_id="t1",
        from_entity="router",
        from_type="service",
        predicate="default_model",
        to_entity="model_v2",
        to_type="model",
        source_text="From June 2026 onward, router default_model became model_v2.",
        source_excerpt="router default_model became model_v2",
        valid_time_start="2026-06-01T00:00:00+00:00",
        valid_time_end=None,
        is_functional=True,
    )
    assert e2["truth_status"] == "active"

    # Point-in-time slice in March 2026 returns ONLY model_v1
    q_mar = rt.kg.query_neighborhood(project_id="p1", entity_name="router", as_of="2026-03-15T00:00:00+00:00")
    assert [e["to_name"] for e in q_mar["edges"]] == ["model_v1"]

    # Overlapping conflicting functional fact flags BOTH as contradicted
    e3 = rt.kg.upsert_fact(
        project_id="p1",
        thread_id="t1",
        from_entity="router",
        from_type="service",
        predicate="default_model",
        to_entity="model_v3_conflict",
        to_type="model",
        source_text="Claim: in July 2026 router default_model is model_v3_conflict.",
        source_excerpt="router default_model is model_v3_conflict",
        valid_time_start="2026-07-01T00:00:00+00:00",
        is_functional=True,
    )
    assert e3["truth_status"] == "contradicted"
    assert e2["edge_id"] in e3["conflicting_edge_ids"]


def test_idle_dreaming_is_proposal_only_until_approved(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")

    # Create and verify a goal
    g = rt.plr.compile_goal(
        GoalCompileInput(
            project_id="p1",
            thread_id="t1",
            title="Switch to WAL mode",
            goal_text="Confirm SQLite WAL eliminates lock timeouts",
            binding_constraint="engineering_representation",
            minimal_floor="Two concurrent readers",
            cheapest_kill_test="Concurrent write test",
            obligations=[
                ObligationInput(
                    ref="o1",
                    title="WAL test passes",
                    satisfaction=SatisfactionSpec(
                        mode="evidence",
                        evidence=EvidenceRequirement(witness_kind="deterministic_test"),
                        description="test passes",
                    ),
                    falsification_condition="SQLITE_BUSY error",
                )
            ],
        )
    )
    rt.plr.submit_witness(
        WitnessSubmitInput(
            goal_id=g["goal_id"],
            obligation_id=g["obligations"]["o1"],
            witness_kind="deterministic_test",
            verdict="verified",
            confidence=1.0,
            confidence_basis="deterministic_compute",
            independence_group="pytest",
            source_artifact_id="run1",
            payload={"ok": True},
        )
    )
    assert rt.plr.close_goal(g["goal_id"])["outcome"] == "verified_conclusion"

    # Run Idle Dreaming-Lite scan -> MUST NOT write directly to memory_items
    before_mem = rt.store.summary_counts()["memory_items"]
    scan = rt.dreaming.run_scan(project_id="p1")
    after_mem = rt.store.summary_counts()["memory_items"]
    assert scan["memory_mutated"] is False
    assert len(scan["created_proposal_ids"]) == 1
    assert before_mem == after_mem

    # Idempotent re-scan skips existing fingerprint
    scan2 = rt.dreaming.run_scan(project_id="p1")
    assert scan2["created_proposal_ids"] == []
    assert scan2["skipped_existing"] == 1

    # Explicit operator approval promotes the memory_candidate
    rev = rt.dreaming.review_proposal(scan["created_proposal_ids"][0], approve=True)
    assert rev["status"] == "approved"
    assert rev["written_memory_id"] is not None
