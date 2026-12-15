"""Portal Engine: Cross-domain structural bridges, fiber geometry, bipartite n_ind, transport & staleness.

Implements SPEC.md §5.2 strictly:
- Pure-NumPy SVD fiber characterization (zero scikit-learn dependency)
- Exact bipartite connected-component independent support counting n_ind (anti-echo-chamber)
- Golden-ratio hardness H(n) = 1 - phi^-(n-2) for n >= 3
- Structural incidence verification (rejects e.g. triangle extrusion -> prism != tetrahedron)
- All 4 Frozen Coherence Tests + real Parity Gate (Form <= Inf)
- Scoped claim-dependency transport (always requires target-domain revalidation)
- Automatic revision-hash staleness invalidation & contradiction demotion
"""

from __future__ import annotations

import hashlib
import json
from collections import deque
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, field_validator

from braind.constants import (
    EXPLANATORY_BASES,
    PHI,
    PORTAL_ASSERTION_ORIGINS,
    PORTAL_DIRECTIONS,
    PORTAL_HARDNESS_MIN_N,
    PORTAL_MIN_HARDNESS_STRONG,
    PORTAL_MIN_I_RE_PROVISIONAL,
    PORTAL_MIN_I_RE_STRONG,
    PORTAL_MIN_N_CONFIRMED,
    PORTAL_MIN_N_STRONG,
    PORTAL_RELATION_KINDS,
    REJECTED_EXPLANATORY_BASES,
)
from braind.db.store import BrainStore, new_id, utcnow_iso
from braind.plr.coherence_anchor import parity_ok


class PortalError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class StructuredRelation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    source: str = Field(min_length=1)
    target: str = Field(min_length=1)


class EndpointSpec(BaseModel):
    """Grounded structured endpoint (bare names or ungrounded prose are rejected)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    domain: str = Field(min_length=1)
    elements: list[str] = Field(min_length=1)
    relations: list[StructuredRelation] = Field(default_factory=list)
    constraint_tags: list[str] = Field(default_factory=list)
    scope: str = Field(min_length=1)
    origin: str = "derived_with_evidence"
    # Optional incidence signature (e.g., {"vertices": 4, "edges": 6, "faces": 4})
    incidence: dict[str, int] = Field(default_factory=dict)

    @field_validator("origin")
    @classmethod
    def _v_origin(cls, v: str) -> str:
        if v not in PORTAL_ASSERTION_ORIGINS:
            raise ValueError(f"Unknown assertion origin: {v!r}")
        return v

    def canonical_hash(self) -> str:
        raw = json.dumps(self.model_dump(), sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class PortalSupportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    independence_group: str = Field(min_length=1)
    source_artifact_id: str = Field(min_length=1)
    summary: str = Field(min_length=3)


class PortalCheckInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1)
    thread_id: str = Field(min_length=1)
    goal_id: str | None = None
    endpoint_a: EndpointSpec
    endpoint_b: EndpointSpec
    shared_middle: dict[str, Any] = Field(default_factory=dict)
    relation_kind: str
    direction: str = "bidirectional"
    element_map: dict[str, str] = Field(default_factory=dict)
    relation_map: dict[str, str] = Field(default_factory=dict)
    constructed_incidence: dict[str, int] = Field(default_factory=dict)
    explanatory_basis: str = "structural"
    novel_prediction: str = ""
    informal_grounding: str = ""
    formal_expression: str = ""
    supports: list[PortalSupportInput] = Field(default_factory=list)
    # Optional geometric fiber matrix (rows = mediating fiber vectors) & endpoint ranks
    fiber_embeddings: list[list[float]] | None = None
    endpoint_rank_max: int | None = None
    actor: str = "agent"

    @field_validator("relation_kind")
    @classmethod
    def _v_rk(cls, v: str) -> str:
        if v not in PORTAL_RELATION_KINDS:
            raise ValueError(f"Unknown portal relation_kind: {v!r}")
        return v

    @field_validator("direction")
    @classmethod
    def _v_dir(cls, v: str) -> str:
        if v not in PORTAL_DIRECTIONS:
            raise ValueError(f"Unknown portal direction: {v!r}")
        return v

    @field_validator("explanatory_basis")
    @classmethod
    def _v_eb(cls, v: str) -> str:
        if v not in EXPLANATORY_BASES:
            raise ValueError(f"Unknown explanatory_basis: {v!r}")
        return v


class PortalTransportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    portal_id: str = Field(min_length=1)
    claim_id: str = Field(min_length=1)
    claim_statement: str = Field(min_length=3)
    required_element_ids: list[str] = Field(default_factory=list)
    required_relation_ids: list[str] = Field(default_factory=list)
    requested_direction: str = "a_to_b"
    current_endpoint_a: EndpointSpec | None = None
    current_endpoint_b: EndpointSpec | None = None
    actor: str = "agent"

    @field_validator("requested_direction")
    @classmethod
    def _v_req_dir(cls, v: str) -> str:
        if v not in PORTAL_DIRECTIONS:
            raise ValueError(f"Unknown requested_direction: {v!r}")
        return v


# ---------------------------------------------------------------------------
# Pure Math Functions (Deterministic, Zero scikit-learn)
# ---------------------------------------------------------------------------


def portal_hardness(n_independent: int) -> float:
    """Golden-ratio hardness H(n) = 1 - phi^-(n-2) for n >= 3, else 0.0."""
    if n_independent < PORTAL_HARDNESS_MIN_N:
        return 0.0
    return round(1.0 - (PHI ** (-(n_independent - 2))), 6)


def count_independent_supports(supports: list[PortalSupportInput]) -> int:
    """Count truly independent supports as connected components of the bipartite graph
    `(independence_group, source_artifact_id)`.

    Anti-echo-chamber rule: 5 paraphrases tracing to 1 shared source or 1 shared group
    collapse into a SINGLE connected component (`n_ind = 1`), never 5.
    """
    if not supports:
        return 0
    adj: dict[str, set[str]] = {}
    for s in supports:
        g = f"grp:{s.independence_group.strip().lower()}"
        a = f"src:{s.source_artifact_id.strip().lower()}"
        adj.setdefault(g, set()).add(a)
        adj.setdefault(a, set()).add(g)

    visited: set[str] = set()
    components = 0
    for node in adj:
        if node in visited:
            continue
        components += 1
        q = deque([node])
        visited.add(node)
        while q:
            cur = q.popleft()
            for nxt in adj[cur]:
                if nxt not in visited:
                    visited.add(nxt)
                    q.append(nxt)
    return components


def characterize_fiber_svd(
    embeddings: list[list[float]],
    *,
    endpoint_rank_max: int | None = None,
) -> dict[str, float]:
    """Pure-NumPy SVD fiber characterization returning delta, within_var, between_var, i_re."""
    X = np.asarray(embeddings, dtype=np.float64)
    if X.ndim != 2 or X.shape[0] < 2 or X.shape[1] < 1:
        return {"delta": -1.0, "within_var": 0.0, "between_var": 0.0, "i_re": 0.0}
    if not np.all(np.isfinite(X)):
        return {"delta": -1.0, "within_var": 0.0, "between_var": 0.0, "i_re": 0.0}

    centroid = X.mean(axis=0)
    centered = X - centroid
    _, svals, _ = np.linalg.svd(centered, full_matrices=False)
    eigvals = svals ** 2
    total_var = float(np.sum(eigvals))
    within_var = float(eigvals[0] / total_var) if total_var > 1e-12 else 0.0
    # Scale-invariant radial spread around the centroid so I_RE is invariant to embedding norm scale
    rms_scale = float(np.sqrt(np.mean(np.sum(centered ** 2, axis=1)))) if centered.size else 1.0
    scaled = centered / max(rms_scale, 1e-12)
    radial_norms = np.linalg.norm(scaled, axis=1)
    between_var = float(np.var(radial_norms))
    i_re = float(within_var / (between_var + 1e-6))

    fiber_rank = int(np.linalg.matrix_rank(X))
    ref_rank = endpoint_rank_max if endpoint_rank_max is not None else max(1, fiber_rank - 1)
    delta = float(fiber_rank - ref_rank)

    return {
        "delta": round(delta, 6),
        "within_var": round(within_var, 6),
        "between_var": round(between_var, 6),
        "i_re": round(i_re, 6),
    }


def verify_incidence(
    endpoint_a: EndpointSpec,
    endpoint_b: EndpointSpec,
    element_map: dict[str, str],
    relation_map: dict[str, str],
    constructed_incidence: dict[str, int],
) -> tuple[bool, str]:
    """Check constructive / structural incidence fidelity.

    Example (canonical negative control):
    Extruding a triangle produces `constructed_incidence = {"vertices": 6, "edges": 9, "faces": 5}`
    (triangular prism), which does NOT match tetrahedron `endpoint_b.incidence = {"vertices": 4, "edges": 6, "faces": 4}`
    -> returns `(False, "incidence_mismatch: ...")`.
    """
    if constructed_incidence and endpoint_b.incidence:
        mismatches = []
        for k, expected in endpoint_b.incidence.items():
            actual = constructed_incidence.get(k)
            if actual != expected:
                mismatches.append(f"{k}:constructed={actual}!=target={expected}")
        if mismatches:
            return False, "incidence_mismatch:" + ",".join(mismatches)

    # Verify mapped relations preserve endpoints under element_map when both maps are provided
    rel_a_by_id = {r.id: r for r in endpoint_a.relations}
    rel_b_by_id = {r.id: r for r in endpoint_b.relations}
    for ra_id, rb_id in relation_map.items():
        if ra_id not in rel_a_by_id or rb_id not in rel_b_by_id:
            return False, f"dangling_relation_map:{ra_id}->{rb_id}"
        ra, rb = rel_a_by_id[ra_id], rel_b_by_id[rb_id]
        if element_map:
            ms = element_map.get(ra.source)
            mt = element_map.get(ra.target)
            if ms is not None and ms != rb.source:
                return False, f"relation_source_mismatch:{ra_id}({ms}!={rb.source})"
            if mt is not None and mt != rb.target:
                return False, f"relation_target_mismatch:{ra_id}({mt}!={rb.target})"

    return True, "incidence_verified"


# ---------------------------------------------------------------------------
# Portal Engine
# ---------------------------------------------------------------------------


class PortalEngine:
    """Manages qualification, persistence, staleness, contradiction, and scoped transport of Portals."""

    def __init__(self, store: BrainStore) -> None:
        self.store = store

    def check_and_record(self, inp: PortalCheckInput) -> dict[str, Any]:
        # 1. Compute coverage sets honestly (exact IDs, never percentages alone)
        a_elems = set(inp.endpoint_a.elements)
        b_elems = set(inp.endpoint_b.elements)
        covered_elems = sorted(k for k, v in inp.element_map.items() if k in a_elems and v in b_elems)
        mapped_targets = {v for k, v in inp.element_map.items() if k in a_elems and v in b_elems}
        unmatched_source = sorted(a_elems - set(covered_elems))
        unmatched_target = sorted(b_elems - mapped_targets)

        a_rels = {r.id for r in inp.endpoint_a.relations}
        b_rels = {r.id for r in inp.endpoint_b.relations}
        covered_rels = sorted(k for k, v in inp.relation_map.items() if k in a_rels and v in b_rels)

        # 2. Structural incidence verification
        inc_ok, inc_detail = verify_incidence(
            inp.endpoint_a,
            inp.endpoint_b,
            inp.element_map,
            inp.relation_map,
            inp.constructed_incidence,
        )

        # 3. Four Frozen Coherence Tests
        # 3a. Bidirectional: isomorphism/equivalence require bijective 1:1 map & bidirectional direction
        if inp.relation_kind in ("isomorphism", "equivalence"):
            is_bijective = (
                inp.direction == "bidirectional"
                and len(covered_elems) == len(a_elems) == len(b_elems)
                and len(mapped_targets) == len(b_elems)
            )
            t_bidir = {"ok": is_bijective, "detail": "bijective" if is_bijective else "not_bijective_or_not_bidirectional"}
        else:
            has_bridge = bool(covered_elems or covered_rels or inp.shared_middle)
            t_bidir = {"ok": has_bridge, "detail": "grounded_mapping" if has_bridge else "empty_mapping"}

        # 3b. Constraints alignment
        ca = {t.lower() for t in inp.endpoint_a.constraint_tags}
        cb = {t.lower() for t in inp.endpoint_b.constraint_tags}
        c_ok = bool(ca & cb) if (ca or cb) else True
        t_const = {
            "ok": c_ok,
            "detail": f"shared={sorted(ca & cb)}" if c_ok else "disjoint_or_missing_constraint_tags",
        }

        # 3c. Explanatory mechanism
        e_ok = inp.explanatory_basis not in REJECTED_EXPLANATORY_BASES
        t_expl = {"ok": e_ok, "detail": inp.explanatory_basis}

        # 3d. Novel testable prediction
        n_ok = len(inp.novel_prediction.strip()) >= 8
        t_novel = {"ok": n_ok, "detail": "non_trivial_prediction" if n_ok else "missing_or_trivial_prediction"}

        coherence_tests = {
            "bidirectional": t_bidir,
            "constraints": t_const,
            "explanatory": t_expl,
            "novel_insight": t_novel,
        }
        all_four_ok = all(t["ok"] for t in coherence_tests.values())

        # 4. Real Parity Gate (Form <= Inf)
        p_ok = parity_ok(
            inp.informal_grounding or f"{inp.endpoint_a.name} {inp.endpoint_b.name} {inp.novel_prediction}",
            inp.formal_expression,
            extra_grounded_tokens=frozenset(inp.endpoint_a.elements) | frozenset(inp.endpoint_b.elements),
        )

        # 5. Bipartite independent support counting & Hardness H(n)
        n_ind = count_independent_supports(inp.supports)
        hardness = portal_hardness(n_ind)

        # 6. Geometric fiber metrics (SVD if embeddings supplied, else structural ratio)
        if inp.fiber_embeddings is not None:
            geom = characterize_fiber_svd(inp.fiber_embeddings, endpoint_rank_max=inp.endpoint_rank_max)
            delta = geom["delta"]
            i_re = geom["i_re"]
        else:
            delta = 1.0 if inp.shared_middle else 0.0
            total_items = max(1, len(a_elems) + len(a_rels))
            i_re = round((len(covered_elems) + len(covered_rels)) / total_items, 6)

        # 7. Portal Status Tier Qualification (SPEC.md §5.2)
        reject_reasons: list[str] = []
        if not inc_ok:
            reject_reasons.append(inc_detail)
        if not all_four_ok:
            failed = [k for k, v in coherence_tests.items() if not v["ok"]]
            reject_reasons.append(f"coherence_failed:{','.join(failed)}")
        if not p_ok:
            reject_reasons.append("parity_failed:Form>Inf")
        if delta < 0.0:
            reject_reasons.append(f"negative_dimensional_lift:{delta}")
        if n_ind < PORTAL_HARDNESS_MIN_N:
            reject_reasons.append(f"n_independent={n_ind}<{PORTAL_HARDNESS_MIN_N}")
        if i_re < PORTAL_MIN_I_RE_PROVISIONAL:
            reject_reasons.append(f"i_re={i_re}<{PORTAL_MIN_I_RE_PROVISIONAL}")

        if reject_reasons:
            status = "rejected"
        elif (
            n_ind >= PORTAL_MIN_N_STRONG
            and i_re >= PORTAL_MIN_I_RE_STRONG
            and hardness >= PORTAL_MIN_HARDNESS_STRONG
        ):
            status = "strong"
        elif n_ind >= PORTAL_MIN_N_CONFIRMED:
            status = "confirmed"
        else:
            status = "provisional"

        coverage_grade = (
            "full"
            if (not unmatched_source and not unmatched_target and len(covered_rels) == len(a_rels))
            else ("partial" if (covered_elems or covered_rels) else "undetermined")
        )

        portal_id = new_id("prt")
        now = utcnow_iso()
        hash_a = inp.endpoint_a.canonical_hash()
        hash_b = inp.endpoint_b.canonical_hash()

        with self.store.transaction() as conn:
            conn.execute(
                """
                INSERT INTO portals(
                    portal_id, project_id, goal_id,
                    endpoint_a_json, endpoint_a_hash, endpoint_b_json, endpoint_b_hash,
                    middle_json, relation_kind, direction,
                    covered_element_ids_json, covered_relation_ids_json,
                    unmatched_source_ids_json, unmatched_target_ids_json,
                    coherence_tests_json, parity_ok, incidence_ok,
                    delta, i_re, n_independent, hardness, portal_status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    portal_id,
                    inp.project_id,
                    inp.goal_id,
                    inp.endpoint_a.model_dump_json(),
                    hash_a,
                    inp.endpoint_b.model_dump_json(),
                    hash_b,
                    json.dumps(inp.shared_middle, sort_keys=True),
                    inp.relation_kind,
                    inp.direction,
                    json.dumps(covered_elems),
                    json.dumps(covered_rels),
                    json.dumps(unmatched_source),
                    json.dumps(unmatched_target),
                    json.dumps(coherence_tests, sort_keys=True),
                    1 if p_ok else 0,
                    1 if inc_ok else 0,
                    delta,
                    i_re,
                    n_ind,
                    hardness,
                    status,
                    now,
                    now,
                ),
            )
            for s in inp.supports:
                conn.execute(
                    """
                    INSERT INTO portal_supports(
                        support_id, portal_id, independence_group, source_artifact_id, summary, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (new_id("psup"), portal_id, s.independence_group, s.source_artifact_id, s.summary, now),
                )
            self.store.append_event(
                conn,
                project_id=inp.project_id,
                thread_id=inp.thread_id,
                goal_id=inp.goal_id,
                event_type="portal_checked",
                actor=inp.actor,
                payload={
                    "portal_id": portal_id,
                    "status": status,
                    "relation_kind": inp.relation_kind,
                    "n_independent": n_ind,
                    "hardness": hardness,
                    "i_re": i_re,
                    "delta": delta,
                    "reject_reasons": reject_reasons,
                },
            )

        return {
            "portal_id": portal_id,
            "portal_status": status,
            "coverage": coverage_grade,
            "covered_element_ids": covered_elems,
            "covered_relation_ids": covered_rels,
            "unmatched_source_ids": unmatched_source,
            "unmatched_target_ids": unmatched_target,
            "coherence_tests": coherence_tests,
            "parity_ok": p_ok,
            "incidence_ok": inc_ok,
            "incidence_detail": inc_detail,
            "delta": delta,
            "i_re": i_re,
            "n_independent": n_ind,
            "hardness": hardness,
            "reject_reasons": reject_reasons,
        }

    def mark_stale_if_changed(
        self,
        portal_id: str,
        *,
        current_endpoint_a: EndpointSpec | None = None,
        current_endpoint_b: EndpointSpec | None = None,
        thread_id: str = "system",
        actor: str = "system",
    ) -> dict[str, Any]:
        """Invalidate a portal to `stale` immediately if either endpoint changed."""
        now = utcnow_iso()
        with self.store.transaction() as conn:
            row = conn.execute("SELECT * FROM portals WHERE portal_id = ?", (portal_id,)).fetchone()
            if row is None:
                raise PortalError("PORTAL_NOT_FOUND", f"Unknown portal_id: {portal_id}")
            reasons: list[str] = []
            if current_endpoint_a is not None and current_endpoint_a.canonical_hash() != row["endpoint_a_hash"]:
                reasons.append("endpoint_a_modified")
            if current_endpoint_b is not None and current_endpoint_b.canonical_hash() != row["endpoint_b_hash"]:
                reasons.append("endpoint_b_modified")
            if reasons:
                reason_str = ",".join(reasons)
                conn.execute(
                    "UPDATE portals SET portal_status = 'stale', stale_reason = ?, updated_at = ? WHERE portal_id = ?",
                    (reason_str, now, portal_id),
                )
                self.store.append_event(
                    conn,
                    project_id=row["project_id"],
                    thread_id=thread_id,
                    goal_id=row["goal_id"],
                    event_type="portal_stale",
                    actor=actor,
                    payload={"portal_id": portal_id, "stale_reason": reason_str},
                )
                return {"portal_id": portal_id, "stale": True, "stale_reason": reason_str}
            return {"portal_id": portal_id, "stale": row["portal_status"] == "stale", "stale_reason": row["stale_reason"]}

    def demote_contradicted(
        self,
        portal_id: str,
        *,
        reason: str,
        thread_id: str = "system",
        actor: str = "verifier",
    ) -> dict[str, Any]:
        """Immediately demote a contradicted portal and sever transport eligibility."""
        now = utcnow_iso()
        with self.store.transaction() as conn:
            row = conn.execute("SELECT * FROM portals WHERE portal_id = ?", (portal_id,)).fetchone()
            if row is None:
                raise PortalError("PORTAL_NOT_FOUND", f"Unknown portal_id: {portal_id}")
            conn.execute(
                "UPDATE portals SET portal_status = 'contradicted', stale_reason = ?, updated_at = ? WHERE portal_id = ?",
                (reason, now, portal_id),
            )
            self.store.append_event(
                conn,
                project_id=row["project_id"],
                thread_id=thread_id,
                goal_id=row["goal_id"],
                event_type="portal_contradicted",
                actor=actor,
                payload={"portal_id": portal_id, "reason": reason},
            )
        return {"portal_id": portal_id, "portal_status": "contradicted", "reason": reason}

    def transport_claim(self, inp: PortalTransportInput, *, thread_id: str = "system") -> dict[str, Any]:
        """Apply Scoped Claim-Dependency Transport Gate (SPEC.md §5.2 #6).

        Crossing a portal ONLY yields candidate target evidence; target-domain revalidation is mandatory.
        """
        # Re-check revision hashes before any transfer
        if inp.current_endpoint_a is not None or inp.current_endpoint_b is not None:
            stale_res = self.mark_stale_if_changed(
                inp.portal_id,
                current_endpoint_a=inp.current_endpoint_a,
                current_endpoint_b=inp.current_endpoint_b,
                thread_id=thread_id,
                actor=inp.actor,
            )
            if stale_res["stale"]:
                return {
                    "eligible": False,
                    "code": "PORTAL_STALE",
                    "stale_reason": stale_res["stale_reason"],
                    "target_revalidation_required": True,
                }

        with self.store.transaction() as conn:
            row = conn.execute("SELECT * FROM portals WHERE portal_id = ?", (inp.portal_id,)).fetchone()
            if row is None:
                raise PortalError("PORTAL_NOT_FOUND", f"Unknown portal_id: {inp.portal_id}")

            status = row["portal_status"]
            if status == "stale":
                return {"eligible": False, "code": "PORTAL_STALE", "stale_reason": row["stale_reason"]}
            if status not in ("confirmed", "strong"):
                return {
                    "eligible": False,
                    "code": "PORTAL_STATUS_INELIGIBLE",
                    "portal_status": status,
                    "detail": "Scoped transport requires portal_status in {'confirmed', 'strong'}",
                }

            # Direction check: never silently invert a non-invertible map
            p_dir = row["direction"]
            rel_kind = row["relation_kind"]
            if p_dir != "bidirectional" and inp.requested_direction != p_dir:
                return {
                    "eligible": False,
                    "code": "DIRECTION_NOT_SUPPORTED",
                    "detail": f"Cannot invert {rel_kind} ({p_dir}) to {inp.requested_direction} without inverse proof",
                }
            if inp.requested_direction == "b_to_a" and rel_kind in ("projection", "construction"):
                return {
                    "eligible": False,
                    "code": "NON_INVERTIBLE_RELATION_KIND",
                    "detail": f"Relation kind {rel_kind!r} cannot be reversed without a separate inverse proof",
                }

            # Complete claim-dependency coverage check
            cov_elems = set(json.loads(row["covered_element_ids_json"]))
            cov_rels = set(json.loads(row["covered_relation_ids_json"]))
            missing_elems = sorted(set(inp.required_element_ids) - cov_elems)
            missing_rels = sorted(set(inp.required_relation_ids) - cov_rels)
            if missing_elems or missing_rels:
                return {
                    "eligible": False,
                    "code": "UNCOVERED_CLAIM_DEPENDENCIES",
                    "missing_element_ids": missing_elems,
                    "missing_relation_ids": missing_rels,
                }

            self.store.append_event(
                conn,
                project_id=row["project_id"],
                thread_id=thread_id,
                goal_id=row["goal_id"],
                event_type="portal_transported",
                actor=inp.actor,
                payload={
                    "portal_id": inp.portal_id,
                    "claim_id": inp.claim_id,
                    "direction": inp.requested_direction,
                    "portal_status": status,
                },
            )

        return {
            "eligible": True,
            "portal_id": inp.portal_id,
            "portal_status": status,
            "claim_id": inp.claim_id,
            "candidate_claim": inp.claim_statement,
            "authority": "candidate_evidence_only",
            "target_revalidation_required": True,
        }

    def list_active_portals(self, project_id: str) -> list[dict[str, Any]]:
        with self.store.readonly() as conn:
            rows = conn.execute(
                """
                SELECT portal_id, relation_kind, direction, portal_status,
                       n_independent, hardness, i_re, delta, endpoint_a_json, endpoint_b_json
                FROM portals
                WHERE project_id = ? AND portal_status IN ('provisional', 'confirmed', 'strong')
                ORDER BY hardness DESC, i_re DESC
                """,
                (project_id,),
            ).fetchall()
        out = []
        for r in rows:
            ea = json.loads(r["endpoint_a_json"])
            eb = json.loads(r["endpoint_b_json"])
            prefix = "[PROVISIONAL] " if r["portal_status"] == "provisional" else ""
            out.append(
                {
                    "portal_id": r["portal_id"],
                    "label": f"{prefix}{ea['name']} ({ea['domain']}) <-> {eb['name']} ({eb['domain']})",
                    "relation_kind": r["relation_kind"],
                    "direction": r["direction"],
                    "portal_status": r["portal_status"],
                    "n_independent": r["n_independent"],
                    "hardness": r["hardness"],
                    "i_re": r["i_re"],
                    "delta": r["delta"],
                }
            )
        return out

    def get_portal(self, portal_id: str) -> dict[str, Any]:
        """Return full portal record along with its persisted bipartite support rows."""
        with self.store.readonly() as conn:
            row = conn.execute("SELECT * FROM portals WHERE portal_id = ?", (portal_id,)).fetchone()
            if row is None:
                raise PortalError("PORTAL_NOT_FOUND", f"Unknown portal_id: {portal_id}")
            supports = [
                dict(s)
                for s in conn.execute(
                    "SELECT support_id, independence_group, source_artifact_id, summary, created_at "
                    "FROM portal_supports WHERE portal_id = ? ORDER BY created_at ASC",
                    (portal_id,),
                ).fetchall()
            ]
        data = dict(row)
        data["supports"] = supports
        return data
