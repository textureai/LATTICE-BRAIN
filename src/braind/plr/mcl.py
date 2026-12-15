"""MCL-Lite: Meta-Control Layer, Policy Lattice, Guard Envelope, Failure Observations,
and Closed-Loop Reflection -> Next-Hypothesis Steering.

Ported cleanly from AI-LAB BOSS-MCL (`plr_meta_controller_*` + `mcl_failure_observations_v1`)
with zero cluster/Postgres dependencies, zero silent exception swallows, and explicit
reflection-to-hypothesis steering over SQLite WAL state.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from braind.constants import (
    COHERENCE_CRISIS_FLOOR,
    MCL_ACTIONS,
    MCL_COLD_START_PRIOR,
    MCL_MIN_SAMPLE,
    MCL_OUTCOME_LABELS,
    PLR_OPERATORS,
)
from braind.db.store import BrainStore, new_id, utcnow_iso

_VALID_ACTIONS = frozenset(MCL_ACTIONS)
_VALID_OUTCOMES = frozenset(MCL_OUTCOME_LABELS)
_VALID_OPERATORS = frozenset(PLR_OPERATORS)

# Orthogonal pivot recommendations when a PLR operator stalls or repeats in LFL
_ORTHOGONAL_OPERATOR_PIVOTS: dict[str, tuple[str, ...]] = {
    "FORWARD": ("CONTRAPOSITIVE", "CONSTRAINT", "COMPUTE"),
    "INVERSE": ("CONSTRAINT", "DIMENSIONAL_REDUCTION", "COMPUTE"),
    "COMPOSITION": ("RECURSIVE_DECOMPOSITION", "DIMENSIONAL_REDUCTION", "INVARIANT"),
    "ANALOGY": ("CONSTRAINT", "CONTRAPOSITIVE", "COMPUTE"),
    "LIMIT": ("BIFURCATION", "NORMALIZATION", "COMPUTE"),
    "EXHAUSTION": ("INVARIANT", "SYMMETRY", "DIMENSIONAL_REDUCTION"),
    "COMPUTE": ("CONTRAPOSITIVE", "CONSTRAINT", "RECURSIVE_DECOMPOSITION"),
}


class MCLError(ValueError):
    """Structured error raised by MCL-Lite."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class MetaControlState:
    """Canonical structured snapshot of a goal/branch reasoning state."""

    goal_id: str
    branch_id: str | None = None
    derivation_kind: str = "general"
    completeness_score: float = 0.0
    contradiction_count: int = 0
    open_obligation_count: int = 0
    discharged_obligation_count: int = 0
    hard_nml_count: int = 0
    pml_branch_count: int = 0
    lfl_dead_end_count: int = 0
    branch_depth: int = 0
    witness_count: int = 0
    replay_verified: bool = False
    goal_status: str = "active"
    branch_status: str = "active"
    last_policy_action: str = "unknown"
    coherence_drift: float = 0.0
    coherence_threshold: float = 1.0 - COHERENCE_CRISIS_FLOOR
    operator_prefix: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "goal_id": self.goal_id,
            "branch_id": self.branch_id,
            "derivation_kind": self.derivation_kind,
            "completeness_score": round(self.completeness_score, 4),
            "contradiction_count": self.contradiction_count,
            "open_obligation_count": self.open_obligation_count,
            "discharged_obligation_count": self.discharged_obligation_count,
            "hard_nml_count": self.hard_nml_count,
            "pml_branch_count": self.pml_branch_count,
            "lfl_dead_end_count": self.lfl_dead_end_count,
            "branch_depth": self.branch_depth,
            "witness_count": self.witness_count,
            "replay_verified": self.replay_verified,
            "goal_status": self.goal_status,
            "branch_status": self.branch_status,
            "last_policy_action": self.last_policy_action,
            "coherence_drift": round(self.coherence_drift, 4),
            "coherence_threshold": round(self.coherence_threshold, 4),
            "operator_prefix": list(self.operator_prefix),
        }


@dataclass
class BossControlEnvelope:
    """BOSS-authored legal action envelope. MCL never widens; only restricts further."""

    allowed_actions: list[str] = field(default_factory=list)
    forbidden_actions: list[str] = field(default_factory=list)
    require_replay_before_promote: bool = False
    require_closure_before_promote: bool = True
    forbid_fork: bool = False
    reasons: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PolicyEdge:
    """Learned utility edge for a (state_signature, action) pair in the Policy Lattice."""

    from_state_signature: str
    action: str
    sample_count: int = 0
    mean_completeness_delta: float = 0.0
    contradiction_reduction_rate: float = 0.0
    stop_success_rate: float = 0.0
    promotion_success_rate: float = 0.0
    checkpoint_value_rate: float = 0.0
    failure_rate: float = 0.0
    success_rate: float = 0.0
    utility_score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "from_state_signature": self.from_state_signature,
            "action": self.action,
            "sample_count": self.sample_count,
            "mean_completeness_delta": round(self.mean_completeness_delta, 4),
            "contradiction_reduction_rate": round(self.contradiction_reduction_rate, 4),
            "stop_success_rate": round(self.stop_success_rate, 4),
            "promotion_success_rate": round(self.promotion_success_rate, 4),
            "checkpoint_value_rate": round(self.checkpoint_value_rate, 4),
            "failure_rate": round(self.failure_rate, 4),
            "success_rate": round(self.success_rate, 4),
            "utility_score": round(self.utility_score, 4),
        }


def build_policy_state_signature(state: MetaControlState) -> str:
    """Bucketed symbolic state signature for Policy Lattice indexing."""
    comp = (
        "closed"
        if state.completeness_score >= 0.99
        else (
            "high"
            if state.completeness_score > 0.70
            else ("medium" if state.completeness_score > 0.30 else "low")
        )
    )
    contra = (
        "severe"
        if state.contradiction_count > 2
        else ("mild" if state.contradiction_count > 0 else "none")
    )
    total_branches = state.pml_branch_count + state.lfl_dead_end_count
    lfl_ratio = state.lfl_dead_end_count / total_branches if total_branches > 0 else 0.0
    lfl_bucket = "high" if lfl_ratio >= 0.50 and state.lfl_dead_end_count >= 2 else ("some" if state.lfl_dead_end_count > 0 else "none")
    depth_bucket = "high" if state.branch_depth >= 5 else ("mid" if state.branch_depth >= 2 else "low")
    replay_bucket = "verified" if state.replay_verified else "unverified"
    parts = [
        f"derivation={(state.derivation_kind or 'general').lower()}",
        f"closure={comp}",
        f"contradiction={contra}",
        f"lfl={lfl_bucket}",
        f"depth={depth_bucket}",
        f"replay={replay_bucket}",
        f"last_action={(state.last_policy_action or 'unknown').lower()}",
    ]
    if state.coherence_drift > 1e-9:
        drift_bucket = "high" if state.coherence_drift > state.coherence_threshold else "low"
        parts.append(f"coherence_drift={drift_bucket}")
    return "|".join(parts)


def compute_meta_action_utility(
    mean_completeness_delta: float,
    contradiction_reduction_rate: float,
    stop_success_rate: float,
    promotion_success_rate: float,
    checkpoint_value_rate: float,
    failure_rate: float,
) -> float:
    """Deterministic control utility (AI-LAB BOSS-MCL §9)."""
    return (
        1.1 * mean_completeness_delta
        + 0.9 * contradiction_reduction_rate
        + 0.7 * stop_success_rate
        + 0.5 * promotion_success_rate
        + 0.4 * checkpoint_value_rate
        - 1.0 * failure_rate
    )


def apply_guards(
    state: MetaControlState,
    envelope: BossControlEnvelope | None = None,
) -> tuple[list[str], dict[str, Any]]:
    """Restrict BOSS envelope to legal actions only; never widens; fails closed to `['defer']`."""
    env = envelope or BossControlEnvelope()
    raw_allowed = set(env.allowed_actions or [])
    raw_forbidden = set(env.forbidden_actions or [])
    allowed = {a for a in raw_allowed if a in _VALID_ACTIONS}
    forbidden = {a for a in raw_forbidden if a in _VALID_ACTIONS}

    diagnostics: dict[str, Any] = {
        "guard_code": "ok",
        "dropped_unknown_allowed_actions": sorted(raw_allowed - _VALID_ACTIONS),
        "dropped_unknown_forbidden_actions": sorted(raw_forbidden - _VALID_ACTIONS),
        "applied_restrictions": [],
        "fail_closed": False,
    }

    # Fail closed if caller specified allowed_actions and NONE were valid
    if raw_allowed and not allowed:
        diagnostics["guard_code"] = "fail_closed_unknown_envelope"
        diagnostics["fail_closed"] = True
        return ["defer"], diagnostics

    if not allowed:
        allowed = set(_VALID_ACTIONS)
    allowed -= forbidden

    is_closed = state.completeness_score >= 0.99 or state.goal_status == "closed" or state.branch_status == "closed"
    is_diag_failure = state.contradiction_count > 2 or state.branch_status == "failed"

    if is_closed:
        allowed &= {"stop"}
        diagnostics["applied_restrictions"].append("branch_or_goal_closed_stop_only")
    elif is_diag_failure:
        allowed &= {"stop", "pivot_counterexample", "checkpoint"}
        diagnostics["applied_restrictions"].append("diagnostic_failure_restrict_expand")

    if env.require_replay_before_promote and not state.replay_verified:
        if "promote" in allowed:
            allowed.discard("promote")
            diagnostics["applied_restrictions"].append("replay_required_before_promote")

    if env.require_closure_before_promote and state.completeness_score < 0.99:
        if "promote" in allowed:
            allowed.discard("promote")
            diagnostics["applied_restrictions"].append("closure_required_before_promote")

    if env.forbid_fork and "fork" in allowed:
        allowed.discard("fork")
        diagnostics["applied_restrictions"].append("forbid_fork")

    if state.coherence_drift > state.coherence_threshold:
        if "promote" in allowed:
            allowed.discard("promote")
            diagnostics["applied_restrictions"].append("coherence_drift_blocks_promote")

    legal = sorted(allowed)
    if not legal:
        diagnostics["guard_code"] = "fail_closed_no_legal_actions"
        diagnostics["fail_closed"] = True
        return ["defer"], diagnostics

    return legal, diagnostics


def _normalize_failure_signature(source: str, raw_reason: str) -> str:
    """Produce a stable, coarse failure signature without leaking raw prompt/code payloads."""
    cleaned = str(raw_reason or "unspecified").strip().lower()
    # Keep only the structured code prefix if formatted as `CODE: detail`
    head = cleaned.split(":", 1)[0].strip() if ":" in cleaned else cleaned[:64]
    head = re.sub(r"[^a-z0-9_.-]+", "_", head).strip("_") or "unspecified"
    return f"{source}:{head[:48]}"


class MCLEngine:
    """Standalone SQLite-backed Meta-Control Layer & Reflection Steering Engine."""

    def __init__(self, store: BrainStore) -> None:
        self.store = store

    def build_state_from_goal(
        self,
        goal_id: str,
        *,
        branch_id: str | None = None,
    ) -> MetaControlState:
        """Compute live `MetaControlState` directly from SQLite tables."""
        with self.store.readonly() as conn:
            goal = conn.execute("SELECT * FROM goals WHERE goal_id = ?", (goal_id,)).fetchone()
            if goal is None:
                raise MCLError("GOAL_NOT_FOUND", f"Unknown goal_id: {goal_id}")

            obligations = conn.execute(
                "SELECT obligation_id, kind, status, proof_status FROM obligations WHERE goal_id = ?",
                (goal_id,),
            ).fetchall()
            mandatory = [o for o in obligations if o["kind"] != "negative" and o["status"] not in ("superseded", "waived")]
            discharged = [o for o in mandatory if o["status"] == "discharged"]
            contradicted = [o for o in obligations if o["status"] == "contradicted" or o["proof_status"] == "contradicted"]
            open_obls = [o for o in mandatory if o["status"] != "discharged"]
            completeness = len(discharged) / len(mandatory) if mandatory else 0.0

            branches = conn.execute(
                "SELECT branch_id, manifold, operator, depth, proof_status FROM branches WHERE goal_id = ? ORDER BY created_at ASC",
                (goal_id,),
            ).fetchall()
            pml_count = sum(1 for b in branches if b["manifold"] == "pml")
            lfl_count = sum(1 for b in branches if b["manifold"] == "lfl")
            max_depth = max((int(b["depth"]) for b in branches), default=0)
            op_prefix = tuple(str(b["operator"]) for b in branches[-10:])

            branch_status = "active"
            if branch_id is not None:
                b_match = [b for b in branches if b["branch_id"] == branch_id]
                if not b_match:
                    raise MCLError("BRANCH_NOT_FOUND", f"Unknown branch_id {branch_id} for goal {goal_id}")
                if b_match[0]["manifold"] == "lfl" or b_match[0]["proof_status"] == "failed":
                    branch_status = "failed"
                elif b_match[0]["proof_status"] in ("verified", "replay_verified"):
                    branch_status = "closed"

            hard_nml_count = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM nml_walls WHERE active = 1 AND severity = 'hard' AND (goal_id = ? OR project_id = ?)",
                    (goal_id, goal["project_id"]),
                ).fetchone()["c"]
            )

            witness_rows = conn.execute(
                "SELECT verdict, witness_kind FROM witnesses WHERE goal_id = ?",
                (goal_id,),
            ).fetchall()
            witness_count = len(witness_rows)
            falsified_witnesses = sum(1 for w in witness_rows if w["verdict"] == "falsified")
            replay_verified = any(
                w["verdict"] == "verified" and w["witness_kind"] == "replay"
                for w in witness_rows
            )

            last_mcl = conn.execute(
                "SELECT chosen_action FROM mcl_telemetry WHERE goal_id = ? ORDER BY created_at DESC LIMIT 1",
                (goal_id,),
            ).fetchone()
            last_action = str(last_mcl["chosen_action"]) if last_mcl else "unknown"

            crisis_count = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM run_events WHERE goal_id = ? AND event_type IN ('boss_crisis_veto', 'coherence_anchor_reset')",
                    (goal_id,),
                ).fetchone()["c"]
            )

        total_branches = pml_count + lfl_count
        lfl_pressure = (lfl_count / total_branches) if total_branches > 0 else 0.0
        coherence_drift = min(1.0, (0.35 * crisis_count) + (0.40 * lfl_pressure if lfl_count >= 3 else 0.0))

        return MetaControlState(
            goal_id=goal_id,
            branch_id=branch_id,
            derivation_kind=str(goal["binding_constraint"]),
            completeness_score=completeness,
            contradiction_count=len(contradicted) + falsified_witnesses,
            open_obligation_count=len(open_obls),
            discharged_obligation_count=len(discharged),
            hard_nml_count=hard_nml_count,
            pml_branch_count=pml_count,
            lfl_dead_end_count=lfl_count,
            branch_depth=max_depth,
            witness_count=witness_count,
            replay_verified=replay_verified,
            goal_status=str(goal["status"]),
            branch_status=branch_status,
            last_policy_action=last_action,
            coherence_drift=coherence_drift,
            operator_prefix=op_prefix,
        )

    def load_policy_edges(
        self,
        *,
        state_signature: str | None = None,
        window_days: int = 30,
    ) -> list[PolicyEdge]:
        """Aggregate `mcl_telemetry` into Policy Lattice edges with deterministic utilities."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max(1, window_days))).isoformat()
        clauses = ["created_at >= ?"]
        params: list[Any] = [cutoff]
        if state_signature is not None:
            clauses.append("state_signature = ?")
            params.append(state_signature)
        sql = f"""
            SELECT state_signature,
                   chosen_action,
                   COUNT(*) AS n,
                   AVG(completeness_delta) AS mean_comp,
                   AVG(CASE WHEN contradiction_delta < 0 THEN 1.0 ELSE 0.0 END) AS contra_red,
                   AVG(CASE WHEN branch_stopped_after = 1 THEN 1.0 ELSE 0.0 END) AS stop_ok,
                   AVG(CASE WHEN promotion_succeeded = 1 THEN 1.0 ELSE 0.0 END) AS prom_ok,
                   AVG(CASE WHEN checkpoint_created = 1 THEN 1.0 ELSE 0.0 END) AS ckpt_ok,
                   AVG(CASE WHEN outcome_label = 'failure' THEN 1.0 ELSE 0.0 END) AS fail_rate
            FROM mcl_telemetry
            WHERE {' AND '.join(clauses)}
            GROUP BY state_signature, chosen_action
        """
        with self.store.readonly() as conn:
            rows = conn.execute(sql, params).fetchall()
        edges: list[PolicyEdge] = []
        for r in rows:
            mean_comp = float(r["mean_comp"] or 0.0)
            contra_red = float(r["contra_red"] or 0.0)
            stop_ok = float(r["stop_ok"] or 0.0)
            prom_ok = float(r["prom_ok"] or 0.0)
            ckpt_ok = float(r["ckpt_ok"] or 0.0)
            fail_rate = float(r["fail_rate"] or 0.0)
            util = compute_meta_action_utility(
                mean_comp, contra_red, stop_ok, prom_ok, ckpt_ok, fail_rate
            )
            edges.append(
                PolicyEdge(
                    from_state_signature=str(r["state_signature"]),
                    action=str(r["chosen_action"]),
                    sample_count=int(r["n"]),
                    mean_completeness_delta=mean_comp,
                    contradiction_reduction_rate=contra_red,
                    stop_success_rate=stop_ok,
                    promotion_success_rate=prom_ok,
                    checkpoint_value_rate=ckpt_ok,
                    failure_rate=fail_rate,
                    success_rate=max(0.0, 1.0 - fail_rate),
                    utility_score=util,
                )
            )
        return edges

    def get_action_effectiveness(
        self,
        *,
        state_signature: str | None = None,
        window_days: int = 30,
    ) -> dict[str, PolicyEdge]:
        """Aggregate effectiveness keyed by action (local signature or global fallback)."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max(1, window_days))).isoformat()
        clauses = ["created_at >= ?"]
        params: list[Any] = [cutoff]
        if state_signature is not None:
            clauses.append("state_signature = ?")
            params.append(state_signature)
        sql = f"""
            SELECT chosen_action,
                   COALESCE(MIN(state_signature), '') AS sig,
                   COUNT(*) AS n,
                   AVG(completeness_delta) AS mean_comp,
                   AVG(CASE WHEN contradiction_delta < 0 THEN 1.0 ELSE 0.0 END) AS contra_red,
                   AVG(CASE WHEN branch_stopped_after = 1 THEN 1.0 ELSE 0.0 END) AS stop_ok,
                   AVG(CASE WHEN promotion_succeeded = 1 THEN 1.0 ELSE 0.0 END) AS prom_ok,
                   AVG(CASE WHEN checkpoint_created = 1 THEN 1.0 ELSE 0.0 END) AS ckpt_ok,
                   AVG(CASE WHEN outcome_label = 'failure' THEN 1.0 ELSE 0.0 END) AS fail_rate
            FROM mcl_telemetry
            WHERE {' AND '.join(clauses)}
            GROUP BY chosen_action
        """
        with self.store.readonly() as conn:
            rows = conn.execute(sql, params).fetchall()
        out: dict[str, PolicyEdge] = {}
        for r in rows:
            action = str(r["chosen_action"])
            mean_comp = float(r["mean_comp"] or 0.0)
            contra_red = float(r["contra_red"] or 0.0)
            stop_ok = float(r["stop_ok"] or 0.0)
            prom_ok = float(r["prom_ok"] or 0.0)
            ckpt_ok = float(r["ckpt_ok"] or 0.0)
            fail_rate = float(r["fail_rate"] or 0.0)
            util = compute_meta_action_utility(
                mean_comp, contra_red, stop_ok, prom_ok, ckpt_ok, fail_rate
            )
            out[action] = PolicyEdge(
                from_state_signature=state_signature or str(r["sig"]),
                action=action,
                sample_count=int(r["n"]),
                mean_completeness_delta=mean_comp,
                contradiction_reduction_rate=contra_red,
                stop_success_rate=stop_ok,
                promotion_success_rate=prom_ok,
                checkpoint_value_rate=ckpt_ok,
                failure_rate=fail_rate,
                success_rate=max(0.0, 1.0 - fail_rate),
                utility_score=util,
            )
        return out

    def recommend_action(
        self,
        goal_id: str,
        *,
        branch_id: str | None = None,
        envelope: BossControlEnvelope | None = None,
        window_days: int = 30,
    ) -> dict[str, Any]:
        """Guard-filter legal actions, then rank via Policy Lattice telemetry or cold-start heuristics."""
        state = self.build_state_from_goal(goal_id, branch_id=branch_id)
        sig = build_policy_state_signature(state)
        legal_actions, guard_diag = apply_guards(state, envelope)

        local_eff = self.get_action_effectiveness(state_signature=sig, window_days=window_days)
        scope_used = "local_signature"
        eff_map = {a: e for a, e in local_eff.items() if a in legal_actions and e.sample_count >= MCL_MIN_SAMPLE}
        if not eff_map:
            global_eff = self.get_action_effectiveness(state_signature=None, window_days=window_days)
            eff_map = {a: e for a, e in global_eff.items() if a in legal_actions and e.sample_count >= MCL_MIN_SAMPLE}
            scope_used = "global_telemetry" if eff_map else "cold_start_rules"

        ranked: list[dict[str, Any]] = []
        for action in legal_actions:
            edge = eff_map.get(action)
            if edge is not None:
                score = edge.utility_score
                samples = edge.sample_count
            else:
                samples = local_eff[action].sample_count if action in local_eff else 0
                score = self._cold_start_score(state, action)
            ranked.append(
                {
                    "action": action,
                    "score": round(score, 4),
                    "sample_count": samples,
                    "learned": edge is not None,
                }
            )

        ranked.sort(key=lambda item: (-item["score"], item["action"]))
        recommended = ranked[0]["action"] if ranked else "defer"
        return {
            "goal_id": goal_id,
            "branch_id": branch_id,
            "recommended_action": recommended,
            "legal_actions": legal_actions,
            "ranked_actions": ranked,
            "state_signature": sig,
            "state": state.to_dict(),
            "policy_source": scope_used,
            "min_sample_threshold": MCL_MIN_SAMPLE,
            "guard_diagnostics": guard_diag,
        }

    @staticmethod
    def _cold_start_score(state: MetaControlState, action: str) -> float:
        """Deterministic advisory heuristic prior before `MCL_MIN_SAMPLE` telemetry exists."""
        if state.completeness_score >= 0.99 or state.goal_status == "closed":
            return 1.0 if action == "stop" else 0.0
        if state.contradiction_count > 0 or state.coherence_drift > state.coherence_threshold:
            if action == "pivot_counterexample":
                return 0.85
            if action == "checkpoint":
                return 0.65
            if action == "retrieve_more_memory":
                return 0.55
        if state.lfl_dead_end_count >= 2 and action == "pivot_counterexample":
            return 0.75
        if action == MCL_COLD_START_PRIOR:
            return 0.50
        if action == "checkpoint":
            return 0.30
        if action == "retrieve_more_memory":
            return 0.25
        return 0.10

    def record_decision(
        self,
        *,
        goal_id: str,
        chosen_action: str,
        completeness_before: float,
        completeness_after: float,
        contradiction_before: int = 0,
        contradiction_after: int = 0,
        branch_id: str | None = None,
        state_signature: str | None = None,
        branch_stopped_after: bool = False,
        promotion_succeeded: bool = False,
        checkpoint_created: bool = False,
        replay_verified_after: bool = False,
        outcome_label: str = "neutral",
        metadata: dict[str, Any] | None = None,
        actor: str = "mcl",
    ) -> dict[str, Any]:
        """Persist a meta-control decision into `mcl_telemetry` and append `mcl_decision_recorded`."""
        if chosen_action not in _VALID_ACTIONS:
            raise MCLError("INVALID_MCL_ACTION", f"Unknown chosen_action: {chosen_action!r}")
        if outcome_label not in _VALID_OUTCOMES:
            raise MCLError("INVALID_OUTCOME_LABEL", f"Unknown outcome_label: {outcome_label!r}")

        comp_before = max(0.0, min(1.0, float(completeness_before)))
        comp_after = max(0.0, min(1.0, float(completeness_after)))
        comp_delta = comp_after - comp_before
        contra_delta = int(contradiction_after) - int(contradiction_before)

        sig = state_signature
        if not sig:
            state = self.build_state_from_goal(goal_id, branch_id=branch_id)
            sig = build_policy_state_signature(state)

        decision_id = new_id("mcl")
        now = utcnow_iso()
        with self.store.transaction() as conn:
            goal = conn.execute(
                "SELECT project_id, thread_id FROM goals WHERE goal_id = ?",
                (goal_id,),
            ).fetchone()
            if goal is None:
                raise MCLError("GOAL_NOT_FOUND", f"Unknown goal_id: {goal_id}")

            conn.execute(
                """
                INSERT INTO mcl_telemetry(
                    decision_id, goal_id, branch_id, state_signature, chosen_action,
                    completeness_before, completeness_after, completeness_delta,
                    contradiction_before, contradiction_after, contradiction_delta,
                    branch_stopped_after, promotion_succeeded, checkpoint_created,
                    replay_verified_after, outcome_label, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision_id,
                    goal_id,
                    branch_id,
                    sig,
                    chosen_action,
                    comp_before,
                    comp_after,
                    comp_delta,
                    int(contradiction_before),
                    int(contradiction_after),
                    contra_delta,
                    1 if branch_stopped_after else 0,
                    1 if promotion_succeeded else 0,
                    1 if checkpoint_created else 0,
                    1 if replay_verified_after else 0,
                    outcome_label,
                    json.dumps(metadata or {}, sort_keys=True),
                    now,
                ),
            )
            self.store.append_event(
                conn,
                project_id=str(goal["project_id"]),
                thread_id=str(goal["thread_id"]),
                goal_id=goal_id,
                event_type="mcl_decision_recorded",
                actor=actor,
                payload={
                    "decision_id": decision_id,
                    "branch_id": branch_id,
                    "state_signature": sig,
                    "chosen_action": chosen_action,
                    "completeness_delta": round(comp_delta, 4),
                    "contradiction_delta": contra_delta,
                    "outcome_label": outcome_label,
                },
            )
        return {
            "decision_id": decision_id,
            "goal_id": goal_id,
            "branch_id": branch_id,
            "state_signature": sig,
            "chosen_action": chosen_action,
            "completeness_delta": round(comp_delta, 4),
            "contradiction_delta": contra_delta,
            "outcome_label": outcome_label,
        }

    def failure_observations(self, goal_id: str, *, limit: int = 100) -> dict[str, Any]:
        """Read-only, bounded, goal-scoped grouping of recorded failure signatures.

        Per `mcl_failure_observations_v1`:
        - Groups identical failure shapes across LFL dead ends, falsified/unverifiable witnesses,
          and failure `run_events`.
        - Retains up to 8 exact reference IDs per signature.
        - Reports `has_more` when bounded sample truncates records.
        - Never exports raw rejected code/prompt text; keeps `diagnosis_status="unclassified"`.
        """
        bounded_limit = max(1, min(int(limit), 200))
        with self.store.readonly() as conn:
            goal = conn.execute("SELECT goal_id FROM goals WHERE goal_id = ?", (goal_id,)).fetchone()
            if goal is None:
                raise MCLError("GOAL_NOT_FOUND", f"Unknown goal_id: {goal_id}")

            raw_records: list[tuple[str, str, str, str]] = []  # (created_at, source, reason, ref_id)

            for r in conn.execute(
                """
                SELECT branch_id, operator, dead_end_reason, created_at
                FROM branches
                WHERE goal_id = ? AND manifold = 'lfl'
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (goal_id, bounded_limit + 1),
            ).fetchall():
                reason = r["dead_end_reason"] or f"lfl_{r['operator']}"
                raw_records.append((str(r["created_at"]), "lfl_branch", str(reason), str(r["branch_id"])))

            for r in conn.execute(
                """
                SELECT witness_id, witness_kind, verdict, created_at
                FROM witnesses
                WHERE goal_id = ? AND verdict IN ('falsified', 'unverifiable')
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (goal_id, bounded_limit + 1),
            ).fetchall():
                raw_records.append(
                    (str(r["created_at"]), "witness", f"{r['verdict']}_{r['witness_kind']}", str(r["witness_id"]))
                )

            for r in conn.execute(
                """
                SELECT event_id, event_type, payload_json, created_at
                FROM run_events
                WHERE goal_id = ? AND event_type IN ('branch_rejected_nml', 'boss_crisis_veto', 'obligation_contradicted')
                ORDER BY seq DESC
                LIMIT ?
                """,
                (goal_id, bounded_limit + 1),
            ).fetchall():
                payload = json.loads(r["payload_json"]) if r["payload_json"] else {}
                reason = str(payload.get("reason") or payload.get("wall_id") or r["event_type"])
                raw_records.append((str(r["created_at"]), str(r["event_type"]), reason, str(r["event_id"])))

        raw_records.sort(key=lambda item: item[0], reverse=True)
        has_more = len(raw_records) > bounded_limit
        sampled = raw_records[:bounded_limit]

        grouped_refs: dict[str, list[str]] = defaultdict(list)
        grouped_counts: Counter[str] = Counter()
        grouped_sources: dict[str, str] = {}
        for _, source, reason, ref_id in sampled:
            sig = _normalize_failure_signature(source, reason)
            grouped_counts[sig] += 1
            grouped_sources[sig] = source
            if len(grouped_refs[sig]) < 8:
                grouped_refs[sig].append(ref_id)

        groups = [
            {
                "signature": sig,
                "source": grouped_sources[sig],
                "occurrences_in_sample": count,
                "refs": grouped_refs[sig],
                "diagnosis_status": "unclassified",
            }
            for sig, count in grouped_counts.most_common()
        ]
        return {
            "goal_id": goal_id,
            "sample_limit": bounded_limit,
            "sampled_failure_count": len(sampled),
            "has_more": has_more,
            "groups": groups,
        }

    def reflect_and_steer(
        self,
        goal_id: str,
        *,
        branch_id: str | None = None,
        envelope: BossControlEnvelope | None = None,
        window_days: int = 30,
        record_event: bool = True,
        actor: str = "mcl",
    ) -> dict[str, Any]:
        """Reflect on the goal's reasoning steps and synthesize next-hypothesis steering guidance.

        Reads PML/LFL branches, operator trajectories, rationales, Hard NML walls,
        witness outcomes, failure observations, and Policy Lattice rankings to steer
        the very next hypothesis generation away from dead ends and stagnant operators.
        """
        rec = self.recommend_action(goal_id, branch_id=branch_id, envelope=envelope, window_days=window_days)
        obs = self.failure_observations(goal_id, limit=100)

        with self.store.readonly() as conn:
            goal = conn.execute(
                "SELECT project_id, thread_id, title, minimal_floor, cheapest_kill_test FROM goals WHERE goal_id = ?",
                (goal_id,),
            ).fetchone()
            if goal is None:
                raise MCLError("GOAL_NOT_FOUND", f"Unknown goal_id: {goal_id}")

            branches = conn.execute(
                """
                SELECT branch_id, manifold, operator, hypothesis, dead_end_reason, rationale, score_sb, proof_status
                FROM branches
                WHERE goal_id = ?
                ORDER BY created_at ASC
                """,
                (goal_id,),
            ).fetchall()
            open_obls = conn.execute(
                """
                SELECT obligation_id, title, status, proof_status, confidence, confidence_basis, falsification_condition
                FROM obligations
                WHERE goal_id = ? AND kind != 'negative' AND status NOT IN ('discharged', 'superseded', 'waived')
                ORDER BY created_at ASC
                """,
                (goal_id,),
            ).fetchall()
            hard_walls = conn.execute(
                """
                SELECT wall_id, statement FROM nml_walls
                WHERE active = 1 AND severity = 'hard' AND (goal_id = ? OR project_id = ?)
                ORDER BY created_at ASC
                """,
                (goal_id, goal["project_id"]),
            ).fetchall()

        op_lfl_counts: Counter[str] = Counter()
        op_pml_counts: Counter[str] = Counter()
        avoid_patterns: list[str] = []
        observed_patterns: list[str] = []

        for b in branches:
            op = str(b["operator"])
            if b["manifold"] == "lfl":
                op_lfl_counts[op] += 1
                reason = str(b["dead_end_reason"] or "refuted").strip()
                hyp = str(b["hypothesis"] or "").strip()[:120]
                avoid_patterns.append(f"[{op}] {hyp} (failed: {reason[:80]})")
            elif b["manifold"] == "pml":
                op_pml_counts[op] += 1

        # Keep most recent 6 distinct dead-end avoid patterns
        avoid_patterns = avoid_patterns[-6:]

        # Identify stagnant/failing operators (>= 2 LFL dead ends OR >= 1 LFL with 0 PML wins)
        deprioritized_ops: list[str] = []
        for op, lfl_n in op_lfl_counts.most_common():
            if lfl_n >= 2 or (lfl_n >= 1 and op_pml_counts[op] == 0):
                deprioritized_ops.append(op)
                observed_patterns.append(
                    f"Operator {op} produced {lfl_n} LFL dead end(s) vs {op_pml_counts[op]} surviving PML branch(es)."
                )

        # Detect recurring failure signatures
        for grp in obs["groups"][:3]:
            if grp["occurrences_in_sample"] >= 2:
                observed_patterns.append(
                    f"Recurring failure signature `{grp['signature']}` occurred {grp['occurrences_in_sample']}x."
                )

        # Detect obligations stalled on weak single-sample evidence (< 0.80)
        stalled_single_sample = [
            o for o in open_obls
            if o["confidence_basis"] == "single_sample" or (float(o["confidence"] or 0.0) > 0.0 and float(o["confidence"]) < 0.80)
        ]
        if stalled_single_sample:
            observed_patterns.append(
                f"{len(stalled_single_sample)} open obligation(s) stalled below 0.80 publish threshold; deterministic verification required."
            )

        # Compute preferred next PLR operators (strictly canonical & avoiding deprioritized ops)
        preferred_ops: list[str] = []
        for bad_op in deprioritized_ops:
            for pivot in _ORTHOGONAL_OPERATOR_PIVOTS.get(bad_op, ("CONTRAPOSITIVE", "CONSTRAINT", "COMPUTE")):
                if pivot in _VALID_OPERATORS and pivot not in deprioritized_ops and pivot not in preferred_ops:
                    preferred_ops.append(pivot)

        if stalled_single_sample and "COMPUTE" not in deprioritized_ops and "COMPUTE" not in preferred_ops:
            preferred_ops.insert(0, "COMPUTE")
        if rec["recommended_action"] == "pivot_counterexample":
            for op in ("CONTRAPOSITIVE", "CONSTRAINT", "COMPUTE"):
                if op not in deprioritized_ops and op not in preferred_ops:
                    preferred_ops.insert(0, op)
        if not preferred_ops:
            for default_op in ("CONSTRAINT", "COMPUTE", "RECURSIVE_DECOMPOSITION"):
                if default_op not in deprioritized_ops:
                    preferred_ops.append(default_op)
        preferred_ops = preferred_ops[:3]

        # Synthesize concise, actionable next-hypothesis guidance string for Context Pack / TaskEnvelope
        next_focus = open_obls[0]["title"] if open_obls else "close verified goal"
        guidance_parts = [
            f"MCL Action: {rec['recommended_action']} (source={rec['policy_source']}).",
            f"Next target obligation: {next_focus}.",
            f"Shift next hypothesis generation to operators: {', '.join(preferred_ops)}.",
        ]
        if deprioritized_ops:
            guidance_parts.append(f"Avoid repeating stagnant operators: {', '.join(deprioritized_ops)}.")
        if avoid_patterns:
            guidance_parts.append(f"Do not retry {len(avoid_patterns)} recorded LFL dead end(s); satisfy all {len(hard_walls)} Hard NML wall(s).")
        if stalled_single_sample:
            guidance_parts.append(f"Run cheapest kill-test (`{goal['cheapest_kill_test']}`) with deterministic compute witness.")
        next_hypothesis_guidance = " ".join(guidance_parts)

        directive = {
            "goal_id": goal_id,
            "branch_id": branch_id,
            "recommended_action": rec["recommended_action"],
            "legal_actions": rec["legal_actions"],
            "policy_source": rec["policy_source"],
            "state_signature": rec["state_signature"],
            "trajectory_summary": {
                "pml_branches": len([b for b in branches if b["manifold"] == "pml"]),
                "lfl_dead_ends": len([b for b in branches if b["manifold"] == "lfl"]),
                "open_obligations": len(open_obls),
                "hard_nml_walls": len(hard_walls),
                "recent_operators": [str(b["operator"]) for b in branches[-5:]],
            },
            "observed_patterns": observed_patterns,
            "avoid_patterns": avoid_patterns,
            "deprioritized_operators": deprioritized_ops,
            "preferred_operators": preferred_ops,
            "next_hypothesis_guidance": next_hypothesis_guidance,
            "failure_observations": obs,
            "guard_diagnostics": rec["guard_diagnostics"],
        }

        if record_event:
            with self.store.transaction() as conn:
                self.store.append_event(
                    conn,
                    project_id=str(goal["project_id"]),
                    thread_id=str(goal["thread_id"]),
                    goal_id=goal_id,
                    event_type="mcl_reflection_steered",
                    actor=actor,
                    payload={
                        "recommended_action": rec["recommended_action"],
                        "state_signature": rec["state_signature"],
                        "deprioritized_operators": deprioritized_ops,
                        "preferred_operators": preferred_ops,
                        "observed_pattern_count": len(observed_patterns),
                        "avoid_pattern_count": len(avoid_patterns),
                    },
                )

        return directive
