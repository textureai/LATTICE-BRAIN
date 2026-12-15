"""Hard NML wall, NO_PATH, S_b scoring, dominance pruning, LFL retention & bounded caps tests."""

from __future__ import annotations

import pytest

from braind.plr.engine import PLRError
from braind.plr.models import (
    BranchScoreComponents,
    BranchStepInput,
    EvidenceRequirement,
    GoalCompileInput,
    NMLWallInput,
    ObligationInput,
    SatisfactionSpec,
)
from braind.runtime import BrainRuntime


def _make_goal(rt: BrainRuntime) -> tuple[str, str]:
    res = rt.plr.compile_goal(
        GoalCompileInput(
            project_id="proj",
            thread_id="th",
            title="Zero-downtime migration",
            goal_text="Migrate DB without locking writes",
            binding_constraint="engineering_representation",
            minimal_floor="Add nullable column",
            cheapest_kill_test="Benchmark lock duration on 1M rows",
            obligations=[
                ObligationInput(
                    ref="o1",
                    title="Schema upgrade passes tests",
                    satisfaction=SatisfactionSpec(
                        mode="evidence",
                        evidence=EvidenceRequirement(witness_kind="deterministic_test"),
                        description="migration test passes",
                    ),
                    falsification_condition="write lock > 50ms",
                )
            ],
            nml_walls=[
                NMLWallInput(
                    severity="hard",
                    statement="Never drop production table",
                    match_tokens=["drop table", "truncate"],
                ),
                NMLWallInput(
                    severity="soft",
                    statement="Avoid temporary shadow copy",
                    match_tokens=["shadow"],
                ),
            ],
        )
    )
    return res["goal_id"], res["obligations"]["o1"]


def test_hard_nml_is_wall_not_penalty_and_yields_no_path(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    gid, oid = _make_goal(rt)

    # Max possible score components STILL rejected by hard NML wall
    res = rt.plr.step_branch(
        BranchStepInput(
            goal_id=gid,
            obligation_id=oid,
            operator="FORWARD",
            hypothesis="Run DROP TABLE users and recreate schema cleanly",
            scores=BranchScoreComponents(
                coherence=1.0,
                invariant_support=1.0,
                novelty=1.0,
                explanatory_gain=1.0,
                falsifiability=1.0,
                reusability=1.0,
                convergence=1.0,
                cost=0.0,
                contradiction_risk=0.0,
            ),
        )
    )
    assert res["accepted"] is False
    assert res["code"] == "HARD_NML_VIOLATED"
    assert res["manifold"] == "lfl"
    assert res["no_path"] is True

    # Closing goal when every candidate hit a hard wall yields explicit NO_PATH
    closure = rt.plr.close_goal(gid)
    assert closure["outcome"] == "no_path"
    assert closure["publishable"] is False
    assert len(closure["blocking_nml_walls"]) >= 1


def test_dominance_pruning_and_lfl_dedup(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    gid, oid = _make_goal(rt)

    weak = rt.plr.step_branch(
        BranchStepInput(
            goal_id=gid,
            obligation_id=oid,
            operator="FORWARD",
            hypothesis="Use shadow backfill with dual writes",
            scores=BranchScoreComponents(coherence=0.6, invariant_support=0.2, explanatory_gain=0.4, cost=0.5, contradiction_risk=0.3),
        )
    )
    assert weak["accepted"] is True
    assert weak["soft_nml_penalty"] == 0.25

    strong = rt.plr.step_branch(
        BranchStepInput(
            goal_id=gid,
            obligation_id=oid,
            operator="INVARIANT",
            hypothesis="Expand-and-contract additive column with trigger",
            scores=BranchScoreComponents(coherence=0.9, invariant_support=0.8, explanatory_gain=0.8, cost=0.2, contradiction_risk=0.1),
        )
    )
    assert strong["accepted"] is True
    assert weak["branch_id"] in strong["pruned_peers"]

    # Re-proposing the pruned branch is caught as already in LFL
    retry = rt.plr.step_branch(
        BranchStepInput(
            goal_id=gid,
            obligation_id=oid,
            operator="FORWARD",
            hypothesis="dual writes with shadow backfill use",
        )
    )
    assert retry["accepted"] is False
    assert retry["code"] == "DEAD_END_ALREADY_IN_LFL"


def test_bounded_strict_fork_and_depth_caps(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    gid, oid = _make_goal(rt)

    root = rt.plr.step_branch(
        BranchStepInput(goal_id=gid, obligation_id=oid, operator="FORWARD", hypothesis="Root hypothesis alpha")
    )
    # 2 child forks allowed
    rt.plr.step_branch(
        BranchStepInput(goal_id=gid, obligation_id=oid, parent_branch_id=root["branch_id"], operator="LIMIT", hypothesis="Child fork beta")
    )
    rt.plr.step_branch(
        BranchStepInput(goal_id=gid, obligation_id=oid, parent_branch_id=root["branch_id"], operator="INVERSE", hypothesis="Child fork gamma")
    )
    # 3rd child fork blocked by MAX_CHILD_FORKS = 2
    with pytest.raises(PLRError) as exc:
        rt.plr.step_branch(
            BranchStepInput(goal_id=gid, obligation_id=oid, parent_branch_id=root["branch_id"], operator="DUALITY", hypothesis="Child fork delta")
        )
    assert exc.value.code == "BRANCH_FORK_CAP"
