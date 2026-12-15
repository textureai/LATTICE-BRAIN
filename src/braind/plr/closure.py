"""Phase 7 Publish Gate & 4 Honest Closure Outcomes (`SPEC.md` §3 #8)."""

from __future__ import annotations

from typing import Any

from braind.constants import PROOF_STATUS_RANK
from braind.plr.models import HonestIncompleteCheckpoint, InterventionProtocol


def evaluate_publish_gate(
    goal_state: dict[str, Any],
    *,
    scope_statement: str = "",
    what_breaks_it: str = "",
    next_intervention: str = "",
    next_observable_result: str = "",
) -> dict[str, Any]:
    """Evaluate a goal strictly into one of four honest terminal outcomes.

    1. `derived_contradiction` — validated falsification/contradiction kills a mandatory obligation
    2. `no_path` — all attempted candidate branches hit hard NML walls (zero PML survivors)
    3. `verified_conclusion` — all mandatory obligations discharged with positive non-vacuous
       evidence, zero hard NML violations, and min confidence >= publish_threshold
    4. `honest_incomplete_checkpoint` — never fabricates closure; emits exact missing pieces
       and next reproducible intervention protocol
    """
    goal = goal_state["goal"]
    obligations = goal_state["obligations"]
    branches = goal_state["branches"]
    nml_walls = goal_state["nml_walls"]
    witnesses = goal_state["witnesses"]
    threshold = float(goal["publish_threshold"])

    mandatory = [
        o
        for o in obligations
        if o["kind"] != "negative"
        and o["criticality"] != "advisory"
        and o["status"] not in ("superseded", "waived")
    ]
    contradicted = [o for o in mandatory if o["status"] == "contradicted"]

    # 1. DERIVED CONTRADICTION
    if contradicted:
        falsifying = [w for w in witnesses if w["verdict"] == "falsified"]
        return {
            "outcome": "derived_contradiction",
            "publishable": False,
            "goal_id": goal["goal_id"],
            "contradicted_obligations": [
                {"obligation_id": o["obligation_id"], "title": o["title"]} for o in contradicted
            ],
            "counterexample_witness_ids": [w["witness_id"] for w in falsifying],
            "surviving_pml_branches": [
                {"branch_id": b["branch_id"], "hypothesis": b["hypothesis"], "score_sb": b["score_sb"]}
                for b in branches
                if b["manifold"] == "pml"
            ],
            "confidence": max((float(w["confidence"]) for w in falsifying), default=0.0),
        }

    # 2. NO PATH EXISTS (all branches blocked by hard NML walls)
    pml_branches = [b for b in branches if b["manifold"] == "pml"]
    hard_blocked = [
        b for b in branches if b["manifold"] == "lfl" and (b["dead_end_reason"] or "").startswith("HARD_NML_VIOLATED")
    ]
    if hard_blocked and not pml_branches and not all(o["status"] == "discharged" for o in mandatory):
        hard_walls = [
            {"wall_id": w["wall_id"], "statement": w["statement"]}
            for w in nml_walls
            if w["severity"] == "hard"
        ]
        return {
            "outcome": "no_path",
            "publishable": False,
            "goal_id": goal["goal_id"],
            "blocking_nml_walls": hard_walls,
            "blocked_branch_count": len(hard_blocked),
            "confidence": 1.0,
        }

    # 3. VERIFIED CONCLUSION (non-vacuous positive evidence + all mandatory discharged + conf >= threshold)
    discharged = [o for o in mandatory if o["status"] == "discharged"]
    missing = [o for o in mandatory if o["status"] != "discharged"]
    verified_witnesses = [w for w in witnesses if w["verdict"] == "verified"]

    if mandatory and not missing and verified_witnesses:
        min_conf = min(float(o["confidence"]) for o in discharged)
        min_proof_rank = min(PROOF_STATUS_RANK.get(o["proof_status"], 0.0) for o in discharged)
        bases = sorted({o["confidence_basis"] for o in discharged if o["confidence_basis"]})
        if min_conf >= threshold and min_proof_rank >= 0.9 and bases != ["single_sample"]:
            best_branch = pml_branches[0] if pml_branches else None
            return {
                "outcome": "verified_conclusion",
                "publishable": True,
                "goal_id": goal["goal_id"],
                "confidence": round(min_conf, 4),
                "confidence_bases": bases,
                "discharged_count": len(discharged),
                "best_branch": (
                    {
                        "branch_id": best_branch["branch_id"],
                        "hypothesis": best_branch["hypothesis"],
                        "score_sb": best_branch["score_sb"],
                    }
                    if best_branch
                    else None
                ),
                "scope": scope_statement or goal["goal_text"],
                "what_breaks_it": what_breaks_it or "; ".join(o["falsification_condition"] for o in discharged),
            }

    # 4. HONEST INCOMPLETE CHECKPOINT (never bluff closure)
    best_branch = pml_branches[0] if pml_branches else None
    current_conf = min((float(o["confidence"]) for o in mandatory), default=0.0) if mandatory else 0.0
    first_missing = missing[0] if missing else (mandatory[0] if mandatory else None)
    best_basis = first_missing["confidence_basis"] if first_missing else None

    verified_starting = (
        f"{len(discharged)}/{len(mandatory)} mandatory obligations discharged"
        if mandatory
        else "No mandatory obligations compiled"
    )
    checkpoint = HonestIncompleteCheckpoint(
        best_candidate=best_branch["hypothesis"] if best_branch else None,
        current_confidence=round(current_conf, 4),
        publish_threshold=threshold,
        confidence_basis=best_basis,
        missing_obligations=[
            {
                "obligation_id": o["obligation_id"],
                "title": o["title"],
                "status": o["status"],
                "proof_status": o["proof_status"],
                "confidence": o["confidence"],
                "falsification_condition": o["falsification_condition"],
            }
            for o in (missing or mandatory)
        ],
        open_contradictions=[
            b["dead_end_reason"] for b in branches if b["dead_end_reason"]
        ],
        next_intervention=InterventionProtocol(
            starting_condition=verified_starting,
            intervention=(
                next_intervention.strip()
                if next_intervention.strip()
                else (
                    f"Produce verified evidence for obligation '{first_missing['title']}'"
                    if first_missing
                    else goal["cheapest_kill_test"]
                )
            ),
            observable_result=(
                next_observable_result.strip()
                if next_observable_result.strip()
                else f"Non-vacuous verified witness raising confidence >= {threshold:.2f}"
            ),
            comparison_baseline=f"Minimal floor: {goal['minimal_floor']}",
            failure_condition=(
                first_missing["falsification_condition"]
                if first_missing
                else "Hard NML violation or counterexample witness"
            ),
            executed=False,
        ),
    )
    return {
        **checkpoint.model_dump(),
        "publishable": False,
        "goal_id": goal["goal_id"],
    }
