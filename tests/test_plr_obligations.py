"""PLR Obligation Graph compiler positive & negative-control tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from braind.plr.engine import PLRError
from braind.plr.models import (
    EvidenceRequirement,
    GoalCompileInput,
    ObligationEdgeInput,
    ObligationInput,
    SatisfactionSpec,
    WitnessSubmitInput,
)
from braind.runtime import BrainRuntime


def _ev_spec(desc: str = "deterministic test passes") -> SatisfactionSpec:
    return SatisfactionSpec(
        mode="evidence",
        evidence=EvidenceRequirement(witness_kind="deterministic_test", min_validated=1, min_confidence=0.80),
        description=desc,
    )


def test_empty_obligation_graph_rejected(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    inp = GoalCompileInput(
        project_id="p1",
        thread_id="t1",
        title="Empty goal",
        goal_text="Should fail",
        binding_constraint="engineering_representation",
        minimal_floor="Minimal test",
        cheapest_kill_test="Run smoke test",
        obligations=[],
    )
    with pytest.raises(PLRError) as exc:
        rt.plr.compile_goal(inp)
    assert exc.value.code == "EMPTY_OBLIGATION_GRAPH"


def test_raw_code_string_in_satisfaction_predicate_rejected():
    with pytest.raises(ValidationError):
        SatisfactionSpec(
            mode="evidence",
            evidence=EvidenceRequirement(witness_kind="support"),
            predicate={"eval": "1 == 1"},
            description="sneaky eval",
        )
    with pytest.raises(ValidationError):
        SatisfactionSpec(
            mode="evidence",
            evidence=EvidenceRequirement(witness_kind="support"),
            predicate={"nested": {"code": "import os"}},
            description="sneaky nested code",
        )


def test_circular_obligation_graph_rejected(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    inp = GoalCompileInput(
        project_id="p1",
        thread_id="t1",
        title="Cyclic goal",
        goal_text="A requires B requires A",
        binding_constraint="physical_math",
        minimal_floor="Single node",
        cheapest_kill_test="Check acyclicity",
        obligations=[
            ObligationInput(ref="a", title="Obl A", satisfaction=_ev_spec(), falsification_condition="A fails"),
            ObligationInput(ref="b", title="Obl B", satisfaction=_ev_spec(), falsification_condition="B fails"),
        ],
        edges=[
            ObligationEdgeInput(from_ref="a", to_ref="b", edge_kind="requires"),
            ObligationEdgeInput(from_ref="b", to_ref="a", edge_kind="requires"),
        ],
    )
    with pytest.raises(PLRError) as exc:
        rt.plr.compile_goal(inp)
    assert exc.value.code == "CIRCULAR_OBLIGATION_GRAPH"


def test_negative_obligation_auto_populates_hard_nml_and_obligation_local_repair(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    compiled = rt.plr.compile_goal(
        GoalCompileInput(
            project_id="p1",
            thread_id="t1",
            title="Build safe parser",
            goal_text="Parse input without shell execution",
            binding_constraint="engineering_representation",
            minimal_floor="Parse 1 token",
            cheapest_kill_test="Fuzz malformed token",
            obligations=[
                ObligationInput(ref="parse", title="Parse JSON safely", satisfaction=_ev_spec(), falsification_condition="crash on valid json"),
                ObligationInput(ref="serialize", title="Serialize canonical output", satisfaction=_ev_spec(), falsification_condition="non-canonical output"),
                ObligationInput(ref="docs", title="Independent README check", satisfaction=_ev_spec(), falsification_condition="missing readme"),
                ObligationInput(
                    ref="no_shell",
                    kind="negative",
                    title="Never invoke subprocess shell",
                    satisfaction=SatisfactionSpec(mode="negative", description="no shell"),
                    falsification_condition="shell=True found",
                ),
            ],
            # serialize requires parse; docs is an unrelated sibling
            edges=[ObligationEdgeInput(from_ref="serialize", to_ref="parse", edge_kind="requires")],
        )
    )
    gid = compiled["goal_id"]
    state = rt.plr.get_goal_state(gid)
    assert any(w["severity"] == "hard" and "shell" in w["statement"].lower() for w in state["nml_walls"])

    # Discharge all three normal obligations
    for ref in ("parse", "serialize", "docs"):
        rt.plr.submit_witness(
            WitnessSubmitInput(
                goal_id=gid,
                obligation_id=compiled["obligations"][ref],
                witness_kind="deterministic_test",
                verdict="verified",
                confidence=1.0,
                confidence_basis="deterministic_compute",
                independence_group=f"pytest:{ref}",
                source_artifact_id=f"run:{ref}",
                payload={"passed": True},
            )
        )

    # Repair `parse` -> MUST reset `parse` and dependent `serialize`, MUST preserve unrelated `docs`
    rep = rt.plr.repair_obligation(goal_id=gid, obligation_id=compiled["obligations"]["parse"], reason="regression_found")
    assert set(rep["reset_obligation_ids"]) == {compiled["obligations"]["parse"], compiled["obligations"]["serialize"]}
    assert compiled["obligations"]["docs"] in rep["preserved_discharged_ids"]
