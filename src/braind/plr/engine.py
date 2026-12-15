"""PLR Engine: Obligation DAG, Hard NML Wall, Branching, Proof Ladder, Override & Local Repair."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any

from braind.constants import (
    MAX_ACTIVE_BRANCHES_PER_GOAL,
    MAX_BRANCH_DEPTH,
    MAX_CHILD_FORKS,
    POSITIVE_PROOF_LADDER,
    PROOF_STATUS_RANK,
    SINGLE_SAMPLE_CONFIDENCE_CAP,
)
from braind.db.store import BrainStore, new_id, utcnow_iso
from braind.plr.closure import evaluate_publish_gate
from braind.verifiers.claim_truth import run_deterministic_command
from braind.verifiers.staleness import capture_code_fingerprint, evaluate_fingerprint_staleness
from braind.plr.models import (
    BranchScoreComponents,
    BranchStepInput,
    GoalCompileInput,
    GoalReviseInput,
    NMLWallInput,
    ObligationRefineInput,
    SatisfactionSpec,
    WitnessSubmitInput,
)

_TOKEN_RE = re.compile(r"[a-z0-9_]+", re.I)


class PLRError(ValueError):
    """Typed PLR invariant failure carrying a machine-readable `code`."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def _normalize_signature(operator: str, hypothesis: str, obligation_id: str | None) -> str:
    tokens = sorted(set(t.lower() for t in _TOKEN_RE.findall(hypothesis)))
    canonical = f"{operator}|{obligation_id or ''}|{' '.join(tokens)}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def _extract_tokens(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN_RE.findall(text) if len(t) >= 2}


def _check_dag_acyclic(nodes: set[str], edges: list[tuple[str, str]]) -> None:
    adj: dict[str, list[str]] = {n: [] for n in nodes}
    indeg: dict[str, int] = {n: 0 for n in nodes}
    for u, v in edges:
        if u not in nodes or v not in nodes:
            raise PLRError("DANGLING_OBLIGATION_EDGE", f"Edge ({u} -> {v}) references unknown obligation ref")
        adj[u].append(v)
        indeg[v] += 1
    q = deque([n for n, d in indeg.items() if d == 0])
    visited = 0
    while q:
        cur = q.popleft()
        visited += 1
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                q.append(nxt)
    if visited != len(nodes):
        raise PLRError("CIRCULAR_OBLIGATION_GRAPH", "Obligation graph contains a cycle")


def _wall_matches(wall_row: sqlite3.Row, text: str, explicit_ids: list[str]) -> bool:
    if wall_row["wall_id"] in explicit_ids:
        return True
    match_tokens = json.loads(wall_row["match_tokens_json"])
    if not match_tokens:
        return False
    lowered = text.lower()
    text_tokens = _extract_tokens(text)
    for tok in match_tokens:
        t = str(tok).strip().lower()
        if not t:
            continue
        if any(not (ch.isalnum() or ch == "_") for ch in t):
            if t in lowered:
                return True
        elif t in text_tokens:
            return True
    return False


def _advance_proof_monotonic(current: str, target: str) -> str:
    if target in ("contradicted", "failed"):
        return target
    if current in ("contradicted", "failed"):
        return current
    if POSITIVE_PROOF_LADDER.index(target) >= POSITIVE_PROOF_LADDER.index(current):
        return target
    return current


class PLREngine:
    """Core PLR state machine over `BrainStore`."""

    def __init__(self, store: BrainStore) -> None:
        self.store = store

    # ------------------------------------------------------------------
    # Phase 1: Constrain & Compile Obligation Graph
    # ------------------------------------------------------------------

    def compile_goal(self, inp: GoalCompileInput) -> dict[str, Any]:
        if not inp.obligations:
            raise PLRError("EMPTY_OBLIGATION_GRAPH", "Cannot compile goal with zero obligations")

        refs = [o.ref for o in inp.obligations]
        if len(set(refs)) != len(refs):
            raise PLRError("DUPLICATE_OBLIGATION_REF", "Obligation refs must be unique within a goal")

        _check_dag_acyclic(set(refs), [(e.from_ref, e.to_ref) for e in inp.edges])

        now = utcnow_iso()
        goal_id = new_id("goal")
        ref_to_id: dict[str, str] = {o.ref: new_id("obl") for o in inp.obligations}
        wall_ids: list[str] = []

        with self.store.transaction() as conn:
            conn.execute(
                """
                INSERT INTO goals(
                    goal_id, project_id, thread_id, title, goal_text,
                    binding_constraint, minimal_floor, cheapest_kill_test,
                    publish_threshold, status, revision, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', 1, ?, ?)
                """,
                (
                    goal_id,
                    inp.project_id,
                    inp.thread_id,
                    inp.title,
                    inp.goal_text,
                    inp.binding_constraint,
                    inp.minimal_floor,
                    inp.cheapest_kill_test,
                    inp.publish_threshold,
                    now,
                    now,
                ),
            )

            for o in inp.obligations:
                oid = ref_to_id[o.ref]
                conn.execute(
                    """
                    INSERT INTO obligations(
                        obligation_id, goal_id, kind, title, satisfaction_spec_json,
                        falsification_condition, criticality, status, proof_status,
                        confidence, rationale, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'eligible', 'unverified', 0.0, ?, ?, ?)
                    """,
                    (
                        oid,
                        goal_id,
                        o.kind,
                        o.title,
                        o.satisfaction.model_dump_json(),
                        o.falsification_condition,
                        o.criticality,
                        o.rationale,
                        now,
                        now,
                    ),
                )
                # NEGATIVE obligations automatically feed hard NML walls
                if o.kind == "negative":
                    wid = new_id("nml")
                    wall_ids.append(wid)
                    conn.execute(
                        """
                        INSERT INTO nml_walls(
                            wall_id, goal_id, project_id, severity, statement,
                            match_tokens_json, provenance, active, created_at
                        ) VALUES (?, ?, ?, 'hard', ?, ?, ?, 1, ?)
                        """,
                        (
                            wid,
                            goal_id,
                            inp.project_id,
                            o.title,
                            json.dumps(sorted(_extract_tokens(o.title))),
                            f"negative_obligation:{oid}",
                            now,
                        ),
                    )

            for e in inp.edges:
                conn.execute(
                    "INSERT INTO obligation_edges(from_id, to_id, edge_kind) VALUES (?, ?, ?)",
                    (ref_to_id[e.from_ref], ref_to_id[e.to_ref], e.edge_kind),
                )

            for w in inp.nml_walls:
                wid = new_id("nml")
                wall_ids.append(wid)
                conn.execute(
                    """
                    INSERT INTO nml_walls(
                        wall_id, goal_id, project_id, severity, statement,
                        match_tokens_json, provenance, active, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        wid,
                        goal_id,
                        inp.project_id,
                        w.severity,
                        w.statement,
                        json.dumps(w.match_tokens),
                        w.provenance,
                        now,
                    ),
                )

            self.store.append_event(
                conn,
                project_id=inp.project_id,
                thread_id=inp.thread_id,
                goal_id=goal_id,
                event_type="goal_compiled",
                actor=inp.actor,
                payload={
                    "title": inp.title,
                    "binding_constraint": inp.binding_constraint,
                    "obligation_count": len(inp.obligations),
                    "nml_wall_count": len(wall_ids),
                    "cheapest_kill_test": inp.cheapest_kill_test,
                },
            )

        return {
            "goal_id": goal_id,
            "obligations": ref_to_id,
            "nml_wall_ids": wall_ids,
            "cheapest_kill_test": inp.cheapest_kill_test,
            "minimal_floor": inp.minimal_floor,
        }

    def refine_obligation(self, inp: ObligationRefineInput) -> dict[str, Any]:
        """Decompose an open obligation into concrete child sub-obligations mid-flight.

        - Adds `child --refines--> parent` edges (consistent with `repair_obligation` dependency traversal).
        - Validates acyclicity across the entire combined obligation DAG before committing.
        - If `supersede_parent=True`, requires at least one mandatory child obligation and marks the parent `superseded`.
        - Reactivates a `paused` goal to `active` and increments `goals.revision`.
        """
        if not inp.obligations:
            raise PLRError("EMPTY_OBLIGATION_GRAPH", "Cannot refine an obligation with zero sub-obligations")

        refs = [o.ref for o in inp.obligations]
        if len(set(refs)) != len(refs):
            raise PLRError("DUPLICATE_OBLIGATION_REF", "Sub-obligation refs must be unique within a refinement")

        now = utcnow_iso()
        ref_to_id: dict[str, str] = {o.ref: new_id("obl") for o in inp.obligations}
        wall_ids: list[str] = []

        with self.store.transaction() as conn:
            goal = conn.execute("SELECT * FROM goals WHERE goal_id = ?", (inp.goal_id,)).fetchone()
            if goal is None:
                raise PLRError("GOAL_NOT_FOUND", f"Unknown goal_id: {inp.goal_id}")
            if goal["status"] == "closed":
                raise PLRError("GOAL_CLOSED", f"Cannot refine obligations on closed goal {inp.goal_id}")

            parent = conn.execute(
                "SELECT * FROM obligations WHERE obligation_id = ? AND goal_id = ?",
                (inp.parent_obligation_id, inp.goal_id),
            ).fetchone()
            if parent is None:
                raise PLRError("OBLIGATION_NOT_FOUND", f"Unknown parent obligation {inp.parent_obligation_id}")

            if inp.supersede_parent:
                if parent["status"] in ("discharged", "superseded"):
                    raise PLRError(
                        "INVALID_SUPERSEDE",
                        f"Cannot supersede obligation in status {parent['status']!r}",
                    )
                has_mandatory_child = any(
                    o.kind != "negative" and o.criticality != "advisory" for o in inp.obligations
                )
                if not has_mandatory_child:
                    raise PLRError(
                        "MANDATORY_CHILD_REQUIRED",
                        "supersede_parent=True requires at least one mandatory (non-negative, non-advisory) child obligation",
                    )

            existing_ids = {
                r["obligation_id"]
                for r in conn.execute(
                    "SELECT obligation_id FROM obligations WHERE goal_id = ?",
                    (inp.goal_id,),
                ).fetchall()
            }
            existing_edges = [
                (r["from_id"], r["to_id"])
                for r in conn.execute(
                    """
                    SELECT from_id, to_id FROM obligation_edges
                    WHERE from_id IN (SELECT obligation_id FROM obligations WHERE goal_id = ?)
                    """,
                    (inp.goal_id,),
                ).fetchall()
            ]

            all_nodes = existing_ids | set(ref_to_id.values())
            new_edge_rows: list[tuple[str, str, str]] = []
            for o in inp.obligations:
                new_edge_rows.append((ref_to_id[o.ref], inp.parent_obligation_id, "refines"))

            for e in inp.edges:
                src = ref_to_id.get(e.from_ref, e.from_ref)
                dst = ref_to_id.get(e.to_ref, e.to_ref)
                if src not in all_nodes or dst not in all_nodes:
                    raise PLRError(
                        "UNKNOWN_EDGE_REF",
                        f"Refinement edge ({e.from_ref!r} -> {e.to_ref!r}) references unknown obligation",
                    )
                if src == dst:
                    raise PLRError("SELF_EDGE", "Self-edges are forbidden in the Obligation Graph")
                new_edge_rows.append((src, dst, e.edge_kind))

            _check_dag_acyclic(all_nodes, existing_edges + [(a, b) for a, b, _ in new_edge_rows])

            for o in inp.obligations:
                oid = ref_to_id[o.ref]
                conn.execute(
                    """
                    INSERT INTO obligations(
                        obligation_id, goal_id, kind, title, satisfaction_spec_json,
                        falsification_condition, criticality, status, proof_status,
                        confidence, rationale, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'eligible', 'unverified', 0.0, ?, ?, ?)
                    """,
                    (
                        oid,
                        inp.goal_id,
                        o.kind,
                        o.title,
                        o.satisfaction.model_dump_json(),
                        o.falsification_condition,
                        o.criticality,
                        o.rationale or inp.reason,
                        now,
                        now,
                    ),
                )
                if o.kind == "negative":
                    wid = new_id("nml")
                    wall_ids.append(wid)
                    conn.execute(
                        """
                        INSERT INTO nml_walls(
                            wall_id, goal_id, project_id, severity, statement,
                            match_tokens_json, provenance, active, created_at
                        ) VALUES (?, ?, ?, 'hard', ?, ?, ?, 1, ?)
                        """,
                        (
                            wid,
                            inp.goal_id,
                            goal["project_id"],
                            o.title,
                            json.dumps(sorted(_extract_tokens(o.title))),
                            f"negative_obligation:{oid}",
                            now,
                        ),
                    )

            for src, dst, kind in new_edge_rows:
                conn.execute(
                    "INSERT OR IGNORE INTO obligation_edges(from_id, to_id, edge_kind) VALUES (?, ?, ?)",
                    (src, dst, kind),
                )

            parent_status = parent["status"]
            if inp.supersede_parent:
                parent_status = "superseded"
                conn.execute(
                    "UPDATE obligations SET status = 'superseded', updated_at = ? WHERE obligation_id = ?",
                    (now, inp.parent_obligation_id),
                )

            new_revision = int(goal["revision"]) + 1
            conn.execute(
                """
                UPDATE goals
                SET status = CASE WHEN status = 'paused' THEN 'active' ELSE status END,
                    revision = ?, updated_at = ?
                WHERE goal_id = ?
                """,
                (new_revision, now, inp.goal_id),
            )

            self.store.append_event(
                conn,
                project_id=goal["project_id"],
                thread_id=goal["thread_id"],
                goal_id=inp.goal_id,
                event_type="goal_compiled",
                actor=inp.actor,
                payload={
                    "action": "obligation_refined",
                    "parent_obligation_id": inp.parent_obligation_id,
                    "parent_status": parent_status,
                    "added_obligations": ref_to_id,
                    "nml_wall_ids": wall_ids,
                    "goal_revision": new_revision,
                    "reason": inp.reason,
                },
            )

        return {
            "goal_id": inp.goal_id,
            "parent_obligation_id": inp.parent_obligation_id,
            "parent_status": parent_status,
            "obligations": ref_to_id,
            "nml_wall_ids": wall_ids,
            "goal_revision": new_revision,
        }

    def revise_goal(self, inp: GoalReviseInput) -> dict[str, Any]:
        """Structurally revise an active/paused goal while preserving verified work and recording an exact diff."""
        add_refs = [o.ref for o in inp.add_obligations]
        if len(set(add_refs)) != len(add_refs):
            raise PLRError("DUPLICATE_OBLIGATION_REF", "Added obligation refs must be unique within a revision")

        now = utcnow_iso()
        ref_to_id: dict[str, str] = {o.ref: new_id("obl") for o in inp.add_obligations}
        added_wall_ids: list[str] = []
        demoted_branches: list[str] = []

        with self.store.transaction() as conn:
            goal = conn.execute("SELECT * FROM goals WHERE goal_id = ?", (inp.goal_id,)).fetchone()
            if goal is None:
                raise PLRError("GOAL_NOT_FOUND", f"Unknown goal_id: {inp.goal_id}")
            if goal["status"] == "closed":
                raise PLRError("GOAL_CLOSED", f"Cannot revise closed goal {inp.goal_id}")

            existing_obls = {
                r["obligation_id"]: dict(r)
                for r in conn.execute(
                    "SELECT * FROM obligations WHERE goal_id = ? ORDER BY created_at ASC, obligation_id ASC",
                    (inp.goal_id,),
                ).fetchall()
            }
            existing_edges = [
                (r["from_id"], r["to_id"])
                for r in conn.execute(
                    """
                    SELECT from_id, to_id FROM obligation_edges
                    WHERE from_id IN (SELECT obligation_id FROM obligations WHERE goal_id = ?)
                    """,
                    (inp.goal_id,),
                ).fetchall()
            ]
            existing_walls = {
                r["wall_id"]: dict(r)
                for r in conn.execute(
                    """
                    SELECT * FROM nml_walls
                    WHERE active = 1 AND project_id = ? AND (goal_id IS NULL OR goal_id = ?)
                    ORDER BY created_at ASC
                    """,
                    (goal["project_id"], inp.goal_id),
                ).fetchall()
            }

            # Validate referenced IDs
            for upd in inp.update_obligations:
                if upd.obligation_id not in existing_obls:
                    raise PLRError("OBLIGATION_NOT_FOUND", f"Unknown obligation_id in update_obligations: {upd.obligation_id}")
            for sid in inp.supersede_obligation_ids:
                if sid not in existing_obls:
                    raise PLRError("OBLIGATION_NOT_FOUND", f"Unknown obligation_id in supersede_obligation_ids: {sid}")
            for wid in inp.deactivate_wall_ids:
                if wid not in existing_walls:
                    raise PLRError("WALL_NOT_FOUND", f"Unknown active wall_id in deactivate_wall_ids: {wid}")

            # Ensure revision never empties all active mandatory obligations
            superseded_set = set(inp.supersede_obligation_ids)
            remaining_mandatory = sum(
                1
                for oid, o in existing_obls.items()
                if oid not in superseded_set
                and o["status"] not in ("superseded", "waived")
                and o["kind"] != "negative"
                and o["criticality"] != "advisory"
            )
            added_mandatory = sum(
                1 for o in inp.add_obligations if o.kind != "negative" and o.criticality != "advisory"
            )
            if (remaining_mandatory + added_mandatory) == 0:
                raise PLRError(
                    "EMPTY_OBLIGATION_GRAPH",
                    "Revision cannot supersede every remaining mandatory obligation without adding a replacement",
                )

            # Validate DAG acyclicity across existing + newly added obligations & edges
            all_nodes = set(existing_obls.keys()) | set(ref_to_id.values())
            new_edge_rows: list[tuple[str, str, str]] = []
            for e in inp.add_edges:
                src = ref_to_id.get(e.from_ref, e.from_ref)
                dst = ref_to_id.get(e.to_ref, e.to_ref)
                if src not in all_nodes or dst not in all_nodes:
                    raise PLRError(
                        "UNKNOWN_EDGE_REF",
                        f"Revision edge ({e.from_ref!r} -> {e.to_ref!r}) references unknown obligation",
                    )
                if src == dst:
                    raise PLRError("SELF_EDGE", "Self-edges are forbidden in the Obligation Graph")
                new_edge_rows.append((src, dst, e.edge_kind))
            _check_dag_acyclic(all_nodes, existing_edges + [(a, b) for a, b, _ in new_edge_rows])

            # 1. Compute & apply goal-level field changes
            tracked_fields = (
                "title",
                "goal_text",
                "binding_constraint",
                "minimal_floor",
                "cheapest_kill_test",
                "publish_threshold",
            )
            fields_changed: dict[str, dict[str, Any]] = {}
            fields_unchanged: list[str] = []
            new_goal_vals: dict[str, Any] = {}
            for field in tracked_fields:
                incoming = getattr(inp, field)
                current_val = goal[field]
                if incoming is not None and incoming != current_val:
                    fields_changed[field] = {"before": current_val, "after": incoming}
                    new_goal_vals[field] = incoming
                else:
                    fields_unchanged.append(field)
                    new_goal_vals[field] = current_val

            from_revision = int(goal["revision"])
            to_revision = from_revision + 1
            new_status = "active" if goal["status"] == "paused" else goal["status"]

            conn.execute(
                """
                UPDATE goals
                SET title = ?, goal_text = ?, binding_constraint = ?,
                    minimal_floor = ?, cheapest_kill_test = ?, publish_threshold = ?,
                    status = ?, revision = ?, updated_at = ?
                WHERE goal_id = ?
                """,
                (
                    new_goal_vals["title"],
                    new_goal_vals["goal_text"],
                    new_goal_vals["binding_constraint"],
                    new_goal_vals["minimal_floor"],
                    new_goal_vals["cheapest_kill_test"],
                    new_goal_vals["publish_threshold"],
                    new_status,
                    to_revision,
                    now,
                    inp.goal_id,
                ),
            )

            # 2. Add new obligations (negative obligations also auto-create hard NML walls)
            added_obls_diff: list[dict[str, Any]] = []
            added_walls_diff: list[dict[str, Any]] = []
            for o in inp.add_obligations:
                oid = ref_to_id[o.ref]
                conn.execute(
                    """
                    INSERT INTO obligations(
                        obligation_id, goal_id, kind, title, satisfaction_spec_json,
                        falsification_condition, criticality, status, proof_status,
                        confidence, rationale, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'eligible', 'unverified', 0.0, ?, ?, ?)
                    """,
                    (
                        oid,
                        inp.goal_id,
                        o.kind,
                        o.title,
                        o.satisfaction.model_dump_json(),
                        o.falsification_condition,
                        o.criticality,
                        o.rationale or inp.reason,
                        now,
                        now,
                    ),
                )
                added_obls_diff.append(
                    {"obligation_id": oid, "ref": o.ref, "title": o.title, "criticality": o.criticality}
                )
                if o.kind == "negative":
                    wid = new_id("nml")
                    added_wall_ids.append(wid)
                    conn.execute(
                        """
                        INSERT INTO nml_walls(
                            wall_id, goal_id, project_id, severity, statement,
                            match_tokens_json, provenance, active, created_at
                        ) VALUES (?, ?, ?, 'hard', ?, ?, ?, 1, ?)
                        """,
                        (
                            wid,
                            inp.goal_id,
                            goal["project_id"],
                            o.title,
                            json.dumps(sorted(_extract_tokens(o.title))),
                            f"negative_obligation:{oid}",
                            now,
                        ),
                    )
                    added_walls_diff.append({"wall_id": wid, "severity": "hard", "statement": o.title})

            for src, dst, kind in new_edge_rows:
                conn.execute(
                    "INSERT OR IGNORE INTO obligation_edges(from_id, to_id, edge_kind) VALUES (?, ?, ?)",
                    (src, dst, kind),
                )

            # 3. Update existing obligations in place
            updated_obls_diff: list[dict[str, Any]] = []
            updated_obl_ids: set[str] = set()
            for upd in inp.update_obligations:
                cur = existing_obls[upd.obligation_id]
                changes: dict[str, dict[str, Any]] = {}
                next_title = cur["title"]
                next_fals = cur["falsification_condition"]
                next_crit = cur["criticality"]
                next_rat = cur["rationale"]
                next_status = cur["status"]
                next_proof = cur["proof_status"]
                next_conf = cur["confidence"]

                if upd.title is not None and upd.title != cur["title"]:
                    changes["title"] = {"before": cur["title"], "after": upd.title}
                    next_title = upd.title
                if upd.falsification_condition is not None and upd.falsification_condition != cur["falsification_condition"]:
                    changes["falsification_condition"] = {
                        "before": cur["falsification_condition"],
                        "after": upd.falsification_condition,
                    }
                    next_fals = upd.falsification_condition
                if upd.criticality is not None and upd.criticality != cur["criticality"]:
                    changes["criticality"] = {"before": cur["criticality"], "after": upd.criticality}
                    next_crit = upd.criticality
                if upd.rationale is not None and upd.rationale != cur["rationale"]:
                    changes["rationale"] = {"before": cur["rationale"], "after": upd.rationale}
                    next_rat = upd.rationale
                if upd.reset_if_discharged and cur["status"] == "discharged":
                    changes["status"] = {"before": "discharged", "after": "eligible"}
                    next_status = "eligible"
                    next_proof = "unverified"
                    next_conf = 0.0

                if changes:
                    conn.execute(
                        """
                        UPDATE obligations
                        SET title = ?, falsification_condition = ?, criticality = ?, rationale = ?,
                            status = ?, proof_status = ?, confidence = ?, updated_at = ?
                        WHERE obligation_id = ?
                        """,
                        (
                            next_title,
                            next_fals,
                            next_crit,
                            next_rat,
                            next_status,
                            next_proof,
                            next_conf,
                            now,
                            upd.obligation_id,
                        ),
                    )
                    updated_obl_ids.add(upd.obligation_id)
                    updated_obls_diff.append(
                        {"obligation_id": upd.obligation_id, "title": next_title, "changes": changes}
                    )

            # 4. Supersede obsolete obligations
            superseded_obls_diff: list[dict[str, Any]] = []
            for sid in inp.supersede_obligation_ids:
                cur = existing_obls[sid]
                if cur["status"] != "superseded":
                    conn.execute(
                        "UPDATE obligations SET status = 'superseded', updated_at = ? WHERE obligation_id = ?",
                        (now, sid),
                    )
                    superseded_obls_diff.append(
                        {"obligation_id": sid, "title": cur["title"], "previous_status": cur["status"]}
                    )

            unchanged_obls_diff = [
                {"obligation_id": oid, "title": o["title"], "status": o["status"]}
                for oid, o in existing_obls.items()
                if oid not in updated_obl_ids and oid not in superseded_set and o["status"] != "superseded"
            ]

            # 5. Add new NML walls (hard walls immediately demote violating PML branches)
            for w in inp.add_nml_walls:
                wid = new_id("nml")
                added_wall_ids.append(wid)
                conn.execute(
                    """
                    INSERT INTO nml_walls(
                        wall_id, goal_id, project_id, severity, statement,
                        match_tokens_json, provenance, active, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        wid,
                        inp.goal_id,
                        goal["project_id"],
                        w.severity,
                        w.statement,
                        json.dumps(w.match_tokens),
                        w.provenance,
                        now,
                    ),
                )
                added_walls_diff.append({"wall_id": wid, "severity": w.severity, "statement": w.statement})
                if w.severity == "hard" and w.match_tokens:
                    wall_row = conn.execute("SELECT * FROM nml_walls WHERE wall_id = ?", (wid,)).fetchone()
                    for b in conn.execute(
                        "SELECT branch_id, hypothesis FROM branches WHERE goal_id = ? AND manifold = 'pml'",
                        (inp.goal_id,),
                    ).fetchall():
                        if _wall_matches(wall_row, b["hypothesis"], []):
                            conn.execute(
                                """
                                UPDATE branches
                                SET manifold = 'lfl', proof_status = 'contradicted',
                                    dead_end_reason = ?, updated_at = ?
                                WHERE branch_id = ?
                                """,
                                (f"HARD_NML_VIOLATED:{wid}", now, b["branch_id"]),
                            )
                            demoted_branches.append(b["branch_id"])

            # 6. Deactivate relaxed walls
            deactivated_set = set(inp.deactivate_wall_ids)
            deactivated_walls_diff: list[dict[str, Any]] = []
            for wid in inp.deactivate_wall_ids:
                conn.execute("UPDATE nml_walls SET active = 0 WHERE wall_id = ?", (wid,))
                deactivated_walls_diff.append(
                    {"wall_id": wid, "statement": existing_walls[wid]["statement"]}
                )

            unchanged_walls_diff = [
                {"wall_id": wid, "severity": w["severity"], "statement": w["statement"]}
                for wid, w in existing_walls.items()
                if wid not in deactivated_set
            ]

            revision_diff = {
                "action": "goal_revised",
                "from_revision": from_revision,
                "to_revision": to_revision,
                "reason": inp.reason,
                "fields_changed": fields_changed,
                "fields_unchanged": fields_unchanged,
                "added_obligations": added_obls_diff,
                "updated_obligations": updated_obls_diff,
                "superseded_obligations": superseded_obls_diff,
                "unchanged_obligations": unchanged_obls_diff,
                "added_walls": added_walls_diff,
                "deactivated_walls": deactivated_walls_diff,
                "unchanged_walls": unchanged_walls_diff,
                "demoted_branches": demoted_branches,
            }

            self.store.append_event(
                conn,
                project_id=goal["project_id"],
                thread_id=goal["thread_id"],
                goal_id=inp.goal_id,
                event_type="goal_compiled",
                actor=inp.actor,
                payload=revision_diff,
            )

        return {
            "goal_id": inp.goal_id,
            "from_revision": from_revision,
            "to_revision": to_revision,
            "status": new_status,
            "obligations": ref_to_id,
            "added_wall_ids": added_wall_ids,
            "demoted_branches": demoted_branches,
            "revision_diff": revision_diff,
        }

    def add_nml_wall(
        self,
        *,
        project_id: str,
        thread_id: str,
        wall: NMLWallInput,
        goal_id: str | None = None,
        actor: str = "operator",
    ) -> dict[str, Any]:
        """Add a hard or soft NML wall; hard walls immediately demote conflicting PML branches to LFL."""
        now = utcnow_iso()
        wid = new_id("nml")
        demoted_branches: list[str] = []

        with self.store.transaction() as conn:
            conn.execute(
                """
                INSERT INTO nml_walls(
                    wall_id, goal_id, project_id, severity, statement,
                    match_tokens_json, provenance, active, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    wid,
                    goal_id,
                    project_id,
                    wall.severity,
                    wall.statement,
                    json.dumps(wall.match_tokens),
                    wall.provenance,
                    now,
                ),
            )
            if wall.severity == "hard" and wall.match_tokens:
                wall_row = conn.execute("SELECT * FROM nml_walls WHERE wall_id = ?", (wid,)).fetchone()
                query = "SELECT branch_id, goal_id, hypothesis FROM branches WHERE manifold = 'pml'"
                params: list[Any] = []
                if goal_id is not None:
                    query += " AND goal_id = ?"
                    params.append(goal_id)
                for b in conn.execute(query, params).fetchall():
                    if _wall_matches(wall_row, b["hypothesis"], []):
                        conn.execute(
                            """
                            UPDATE branches
                            SET manifold = 'lfl', proof_status = 'contradicted',
                                dead_end_reason = ?, updated_at = ?
                            WHERE branch_id = ?
                            """,
                            (f"HARD_NML_VIOLATED:{wid}", now, b["branch_id"]),
                        )
                        demoted_branches.append(b["branch_id"])

            self.store.append_event(
                conn,
                project_id=project_id,
                thread_id=thread_id,
                goal_id=goal_id,
                event_type="nml_added",
                actor=actor,
                payload={
                    "wall_id": wid,
                    "severity": wall.severity,
                    "statement": wall.statement,
                    "demoted_branches": demoted_branches,
                },
            )

        return {
            "wall_id": wid,
            "severity": wall.severity,
            "demoted_branches": demoted_branches,
        }

    # ------------------------------------------------------------------
    # Phase 2: Branch-Native Derivation, Hard NML Wall & Dominance
    # ------------------------------------------------------------------

    def step_branch(self, inp: BranchStepInput) -> dict[str, Any]:
        now = utcnow_iso()
        sig = _normalize_signature(inp.operator, inp.hypothesis, inp.obligation_id)

        with self.store.transaction() as conn:
            goal = conn.execute("SELECT * FROM goals WHERE goal_id = ?", (inp.goal_id,)).fetchone()
            if goal is None:
                raise PLRError("GOAL_NOT_FOUND", f"Unknown goal_id: {inp.goal_id}")
            if goal["status"] == "paused":
                conn.execute(
                    "UPDATE goals SET status = 'active', updated_at = ? WHERE goal_id = ? AND status = 'paused'",
                    (now, inp.goal_id),
                )

            # 1. Safeguard caps: parent depth & fork limits
            depth = 0
            if inp.parent_branch_id:
                parent = conn.execute(
                    "SELECT * FROM branches WHERE branch_id = ? AND goal_id = ?",
                    (inp.parent_branch_id, inp.goal_id),
                ).fetchone()
                if parent is None:
                    raise PLRError("PARENT_BRANCH_NOT_FOUND", f"Unknown parent branch {inp.parent_branch_id}")
                depth = int(parent["depth"]) + 1
                if depth > MAX_BRANCH_DEPTH:
                    raise PLRError(
                        "BRANCH_DEPTH_CAP",
                        f"Branch depth {depth} exceeds bounded_strict cap {MAX_BRANCH_DEPTH}; checkpoint first",
                    )
                if int(parent["child_fork_count"]) >= MAX_CHILD_FORKS:
                    raise PLRError(
                        "BRANCH_FORK_CAP",
                        f"Parent branch already has {parent['child_fork_count']} child forks (cap {MAX_CHILD_FORKS})",
                    )

            # 2. Structural deduplication (also prevents retrying LFL dead ends silently)
            dup = conn.execute(
                "SELECT branch_id, manifold, dead_end_reason FROM branches WHERE goal_id = ? AND structural_signature = ?",
                (inp.goal_id, sig),
            ).fetchone()
            if dup is not None:
                return {
                    "accepted": False,
                    "code": "DUPLICATE_BRANCH" if dup["manifold"] == "pml" else "DEAD_END_ALREADY_IN_LFL",
                    "existing_branch_id": dup["branch_id"],
                    "existing_manifold": dup["manifold"],
                    "dead_end_reason": dup["dead_end_reason"],
                }

            # 3. HARD NML FILTER — EXECUTES BEFORE SCORING (WALL, NOT PENALTY)
            walls = conn.execute(
                """
                SELECT * FROM nml_walls
                WHERE active = 1 AND project_id = ? AND (goal_id IS NULL OR goal_id = ?)
                """,
                (goal["project_id"], inp.goal_id),
            ).fetchall()

            hard_hits: list[dict[str, str]] = []
            soft_penalty = 0.0
            for w in walls:
                if _wall_matches(w, inp.hypothesis, inp.explicit_nml_violations):
                    if w["severity"] == "hard":
                        hard_hits.append({"wall_id": w["wall_id"], "statement": w["statement"]})
                    else:
                        soft_penalty += 0.25

            branch_id = new_id("br")
            score_sb = inp.scores.compute_sb(soft_nml_penalty=soft_penalty)

            if hard_hits:
                reason = "HARD_NML_VIOLATED: " + "; ".join(h["statement"] for h in hard_hits)
                conn.execute(
                    """
                    INSERT INTO branches(
                        branch_id, goal_id, obligation_id, parent_branch_id,
                        manifold, operator, hypothesis, structural_signature,
                        depth, child_fork_count, score_components_json, score_sb,
                        proof_status, dead_end_reason, rationale, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'lfl', ?, ?, ?, ?, 0, ?, ?, 'contradicted', ?, ?, ?, ?)
                    """,
                    (
                        branch_id,
                        inp.goal_id,
                        inp.obligation_id,
                        inp.parent_branch_id,
                        inp.operator,
                        inp.hypothesis,
                        sig,
                        depth,
                        inp.scores.model_dump_json(),
                        score_sb,
                        reason,
                        inp.rationale,
                        now,
                        now,
                    ),
                )
                self.store.append_event(
                    conn,
                    project_id=goal["project_id"],
                    thread_id=goal["thread_id"],
                    goal_id=inp.goal_id,
                    event_type="branch_rejected_nml",
                    actor=inp.actor,
                    payload={"branch_id": branch_id, "hard_walls": hard_hits, "operator": inp.operator, "rationale": inp.rationale},
                )
                pml_remaining = conn.execute(
                    "SELECT COUNT(*) AS c FROM branches WHERE goal_id = ? AND manifold = 'pml'",
                    (inp.goal_id,),
                ).fetchone()["c"]
                return {
                    "accepted": False,
                    "code": "HARD_NML_VIOLATED",
                    "branch_id": branch_id,
                    "manifold": "lfl",
                    "hard_walls": hard_hits,
                    "no_path": pml_remaining == 0,
                }

            # 4. Explicit dead-end recording to LFL
            if inp.mark_dead_end:
                conn.execute(
                    """
                    INSERT INTO branches(
                        branch_id, goal_id, obligation_id, parent_branch_id,
                        manifold, operator, hypothesis, structural_signature,
                        depth, child_fork_count, score_components_json, score_sb,
                        proof_status, dead_end_reason, rationale, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'lfl', ?, ?, ?, ?, 0, ?, ?, 'failed', ?, ?, ?, ?)
                    """,
                    (
                        branch_id,
                        inp.goal_id,
                        inp.obligation_id,
                        inp.parent_branch_id,
                        inp.operator,
                        inp.hypothesis,
                        sig,
                        depth,
                        inp.scores.model_dump_json(),
                        score_sb,
                        inp.dead_end_reason or "explicit_dead_end",
                        inp.rationale,
                        now,
                        now,
                    ),
                )
                self.store.append_event(
                    conn,
                    project_id=goal["project_id"],
                    thread_id=goal["thread_id"],
                    goal_id=inp.goal_id,
                    event_type="branch_demoted_lfl",
                    actor=inp.actor,
                    payload={"branch_id": branch_id, "reason": inp.dead_end_reason or "explicit_dead_end", "rationale": inp.rationale},
                )
                return {
                    "accepted": True,
                    "branch_id": branch_id,
                    "manifold": "lfl",
                    "score_sb": score_sb,
                    "dead_end_reason": inp.dead_end_reason or "explicit_dead_end",
                }

            # 5. Active branch cap guard
            active_count = conn.execute(
                "SELECT COUNT(*) AS c FROM branches WHERE goal_id = ? AND manifold = 'pml'",
                (inp.goal_id,),
            ).fetchone()["c"]
            if active_count >= MAX_ACTIVE_BRANCHES_PER_GOAL:
                raise PLRError(
                    "ACTIVE_BRANCH_CAP",
                    f"Active PML branches reached cap {MAX_ACTIVE_BRANCHES_PER_GOAL}; prune or checkpoint first",
                )

            # 6. Dominance check against active PML branches on same obligation
            peers = conn.execute(
                """
                SELECT branch_id, score_components_json FROM branches
                WHERE goal_id = ? AND manifold = 'pml' AND (obligation_id IS ? OR (? IS NULL AND obligation_id IS NULL))
                """,
                (inp.goal_id, inp.obligation_id, inp.obligation_id),
            ).fetchall()

            dominated_by: str | None = None
            pruned_peers: list[str] = []
            for p in peers:
                peer_scores = BranchScoreComponents.model_validate_json(p["score_components_json"])
                if peer_scores.dominates(inp.scores):
                    dominated_by = p["branch_id"]
                    break

            manifold = "lfl" if dominated_by else "pml"
            proof_status = "constraint_valid" if manifold == "pml" else "partial"

            conn.execute(
                """
                INSERT INTO branches(
                    branch_id, goal_id, obligation_id, parent_branch_id,
                    manifold, operator, hypothesis, structural_signature,
                    depth, child_fork_count, score_components_json, score_sb,
                    proof_status, dominated_by, dead_end_reason, rationale, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    branch_id,
                    inp.goal_id,
                    inp.obligation_id,
                    inp.parent_branch_id,
                    manifold,
                    inp.operator,
                    inp.hypothesis,
                    sig,
                    depth,
                    inp.scores.model_dump_json(),
                    score_sb,
                    proof_status,
                    dominated_by,
                    f"dominated_by:{dominated_by}" if dominated_by else None,
                    inp.rationale,
                    now,
                    now,
                ),
            )

            if inp.parent_branch_id:
                conn.execute(
                    "UPDATE branches SET child_fork_count = child_fork_count + 1, updated_at = ? WHERE branch_id = ?",
                    (now, inp.parent_branch_id),
                )

            if manifold == "pml":
                for p in peers:
                    peer_scores = BranchScoreComponents.model_validate_json(p["score_components_json"])
                    if inp.scores.dominates(peer_scores):
                        conn.execute(
                            """
                            UPDATE branches
                            SET manifold = 'lfl', dominated_by = ?,
                                dead_end_reason = ?, updated_at = ?
                            WHERE branch_id = ?
                            """,
                            (branch_id, f"dominated_by:{branch_id}", now, p["branch_id"]),
                        )
                        pruned_peers.append(p["branch_id"])

            self.store.append_event(
                conn,
                project_id=goal["project_id"],
                thread_id=goal["thread_id"],
                goal_id=inp.goal_id,
                event_type="branch_pruned_dominated" if dominated_by else "branch_created",
                actor=inp.actor,
                payload={
                    "branch_id": branch_id,
                    "manifold": manifold,
                    "operator": inp.operator,
                    "score_sb": score_sb,
                    "dominated_by": dominated_by,
                    "pruned_peers": pruned_peers,
                    "rationale": inp.rationale,
                },
            )

        return {
            "accepted": True,
            "branch_id": branch_id,
            "manifold": manifold,
            "score_sb": score_sb,
            "soft_nml_penalty": soft_penalty,
            "dominated_by": dominated_by,
            "pruned_peers": pruned_peers,
        }

    # ------------------------------------------------------------------
    # Phase 5: Non-Vacuous Witnesses, Proof Ladder & Deterministic Override
    # ------------------------------------------------------------------

    def submit_witness(self, inp: WitnessSubmitInput) -> dict[str, Any]:
        """Persist a typed witness, enforce 0.50 single-sample cap & anti-vacuity, and update proof status."""
        if not inp.payload:
            raise PLRError("VACUOUS_WITNESS_PAYLOAD", "Witness payload must be non-empty positive evidence")

        # Strict evidence hierarchy enforcement
        effective_confidence = float(inp.confidence)
        capped = False
        if inp.confidence_basis == "single_sample" and effective_confidence > SINGLE_SAMPLE_CONFIDENCE_CAP:
            effective_confidence = SINGLE_SAMPLE_CONFIDENCE_CAP
            capped = True
        if inp.verdict == "unverifiable":
            effective_confidence = 0.0

        canonical_payload = json.dumps(inp.payload, sort_keys=True)
        payload_hash = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()
        wid = new_id("wit")
        now = utcnow_iso()
        overridden_branches: list[str] = []

        with self.store.transaction() as conn:
            goal = conn.execute("SELECT * FROM goals WHERE goal_id = ?", (inp.goal_id,)).fetchone()
            if goal is None:
                raise PLRError("GOAL_NOT_FOUND", f"Unknown goal_id: {inp.goal_id}")
            obl = conn.execute(
                "SELECT * FROM obligations WHERE obligation_id = ? AND goal_id = ?",
                (inp.obligation_id, inp.goal_id),
            ).fetchone()
            if obl is None:
                raise PLRError("OBLIGATION_NOT_FOUND", f"Unknown obligation {inp.obligation_id}")
            if goal["status"] == "paused":
                conn.execute(
                    "UPDATE goals SET status = 'active', updated_at = ? WHERE goal_id = ? AND status = 'paused'",
                    (now, inp.goal_id),
                )

            conn.execute(
                """
                INSERT INTO witnesses(
                    witness_id, goal_id, obligation_id, branch_id,
                    witness_kind, verdict, confidence, confidence_basis,
                    independence_group, source_artifact_id, payload_json,
                    payload_sha256, code_fingerprint_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    wid,
                    inp.goal_id,
                    inp.obligation_id,
                    inp.branch_id,
                    inp.witness_kind,
                    inp.verdict,
                    effective_confidence,
                    inp.confidence_basis,
                    inp.independence_group,
                    inp.source_artifact_id,
                    canonical_payload,
                    payload_hash,
                    json.dumps(inp.code_fingerprint, sort_keys=True) if inp.code_fingerprint else None,
                    now,
                ),
            )

            # Deterministic overrides intuition: exact compute falsifying/superseding intuitive branches
            if inp.confidence_basis == "deterministic_compute" and inp.verdict == "falsified":
                conflicting = conn.execute(
                    """
                    SELECT branch_id FROM branches
                    WHERE goal_id = ? AND obligation_id = ? AND manifold = 'pml'
                    """,
                    (inp.goal_id, inp.obligation_id),
                ).fetchall()
                for cb in conflicting:
                    if inp.branch_id and cb["branch_id"] == inp.branch_id:
                        continue
                    conn.execute(
                        """
                        UPDATE branches
                        SET manifold = 'lfl', proof_status = 'contradicted',
                            dead_end_reason = ?, updated_at = ?
                        WHERE branch_id = ?
                        """,
                        (f"deterministic_override:{wid}", now, cb["branch_id"]),
                    )
                    overridden_branches.append(cb["branch_id"])
                if overridden_branches:
                    self.store.append_event(
                        conn,
                        project_id=goal["project_id"],
                        thread_id=goal["thread_id"],
                        goal_id=inp.goal_id,
                        event_type="deterministic_override",
                        actor=inp.actor,
                        payload={
                            "witness_id": wid,
                            "obligation_id": inp.obligation_id,
                            "overridden_branches": overridden_branches,
                        },
                    )

            # Recompute obligation proof status & discharge strictly from validated witnesses
            spec = SatisfactionSpec.model_validate_json(obl["satisfaction_spec_json"])
            new_status = obl["status"]
            new_proof = obl["proof_status"]
            new_conf = float(obl["confidence"])
            new_basis = obl["confidence_basis"]

            if inp.verdict == "falsified":
                new_status = "contradicted"
                new_proof = "contradicted"
                new_conf = effective_confidence
                new_basis = inp.confidence_basis
                if inp.branch_id:
                    conn.execute(
                        """
                        UPDATE branches SET manifold = 'lfl', proof_status = 'contradicted',
                            dead_end_reason = ?, updated_at = ?
                        WHERE branch_id = ?
                        """,
                        (f"falsified_by:{wid}", now, inp.branch_id),
                    )
            elif inp.verdict == "verified":
                verified_rows = conn.execute(
                    """
                    SELECT witness_kind, confidence, confidence_basis, independence_group, source_artifact_id, created_at
                    FROM witnesses
                    WHERE obligation_id = ? AND verdict = 'verified'
                    """,
                    (inp.obligation_id,),
                ).fetchall()

                req = spec.evidence
                cutoff_dt: datetime | None = None
                if req is not None and req.freshness_max_age_seconds is not None:
                    cutoff_dt = datetime.now(timezone.utc) - timedelta(seconds=req.freshness_max_age_seconds)

                matching = []
                for r in verified_rows:
                    if req is not None and r["witness_kind"] != req.witness_kind and r["confidence_basis"] != "deterministic_compute":
                        continue
                    if cutoff_dt is not None:
                        w_dt = datetime.fromisoformat(r["created_at"])
                        if w_dt < cutoff_dt:
                            continue
                    matching.append(r)
                indep_groups = {
                    (r["independence_group"], r["source_artifact_id"]) for r in matching
                }
                distinct_groups = {r["independence_group"] for r in matching}

                # Determine authoritative confidence across matching verified witnesses
                best_conf = max((float(r["confidence"]) for r in matching), default=0.0)
                best_basis = inp.confidence_basis
                for r in matching:
                    if r["confidence_basis"] == "deterministic_compute":
                        best_basis = "deterministic_compute"
                        best_conf = max(best_conf, float(r["confidence"]))
                        break
                    if r["confidence_basis"] == "formal_closure" and best_basis != "deterministic_compute":
                        best_basis = "formal_closure"

                # Multiple independent single_sample passes upgrade to self_consistency only with >=3 independent groups
                if best_basis == "single_sample" and len(distinct_groups) >= 3:
                    best_basis = "self_consistency"
                    best_conf = min(0.50 + 0.50 * 1.0, 0.95)

                min_validated = req.min_validated if req else 1
                min_indep = req.require_independent_groups if req else 1
                min_conf = req.min_confidence if req else float(goal["publish_threshold"])

                meets_req = (
                    len(indep_groups) >= min_validated
                    and len(distinct_groups) >= min_indep
                    and best_conf >= min_conf
                    and best_basis != "single_sample"
                )

                if meets_req:
                    target_proof = (
                        "replay_verified"
                        if best_basis in ("deterministic_compute", "formal_closure")
                        else "verified"
                    )
                    new_proof = _advance_proof_monotonic(obl["proof_status"], target_proof)
                    new_status = "discharged"
                else:
                    new_proof = _advance_proof_monotonic(obl["proof_status"], "witness_supported")
                    if new_status != "discharged":
                        new_status = "candidate_satisfied"

                new_conf = best_conf
                new_basis = best_basis

                if inp.branch_id:
                    b_row = conn.execute(
                        "SELECT proof_status FROM branches WHERE branch_id = ?", (inp.branch_id,)
                    ).fetchone()
                    if b_row is not None:
                        bp = _advance_proof_monotonic(b_row["proof_status"], new_proof)
                        conn.execute(
                            "UPDATE branches SET proof_status = ?, updated_at = ? WHERE branch_id = ?",
                            (bp, now, inp.branch_id),
                        )

            # Note: `verdict == "unverifiable"` NEVER advances status or proof_status (anti-vacuity!)

            conn.execute(
                """
                UPDATE obligations
                SET status = ?, proof_status = ?, confidence = ?, confidence_basis = ?, updated_at = ?
                WHERE obligation_id = ?
                """,
                (new_status, new_proof, new_conf, new_basis, now, inp.obligation_id),
            )

            self.store.append_event(
                conn,
                project_id=goal["project_id"],
                thread_id=goal["thread_id"],
                goal_id=inp.goal_id,
                event_type="witness_submitted",
                actor=inp.actor,
                payload={
                    "witness_id": wid,
                    "obligation_id": inp.obligation_id,
                    "verdict": inp.verdict,
                    "effective_confidence": effective_confidence,
                    "capped_single_sample": capped,
                    "obligation_status": new_status,
                    "proof_status": new_proof,
                },
            )
            if new_status == "discharged" and obl["status"] != "discharged":
                self.store.append_event(
                    conn,
                    project_id=goal["project_id"],
                    thread_id=goal["thread_id"],
                    goal_id=inp.goal_id,
                    event_type="obligation_discharged",
                    actor=inp.actor,
                    payload={"obligation_id": inp.obligation_id, "proof_status": new_proof, "confidence": new_conf},
                )
            elif new_status == "contradicted":
                self.store.append_event(
                    conn,
                    project_id=goal["project_id"],
                    thread_id=goal["thread_id"],
                    goal_id=inp.goal_id,
                    event_type="obligation_contradicted",
                    actor=inp.actor,
                    payload={"obligation_id": inp.obligation_id, "witness_id": wid},
                )

        return {
            "witness_id": wid,
            "verdict": inp.verdict,
            "effective_confidence": effective_confidence,
            "capped_single_sample": capped,
            "obligation_status": new_status,
            "proof_status": new_proof,
            "obligation_confidence": new_conf,
            "obligation_confidence_basis": new_basis,
            "overridden_branches": overridden_branches,
        }

    # ------------------------------------------------------------------
    # Unforgeable Server-Executed Deterministic Witness (#1) & Staleness (#2)
    # ------------------------------------------------------------------

    def verify_command(
        self,
        *,
        goal_id: str,
        obligation_id: str,
        argv: list[str],
        cwd: str | None = None,
        watch_paths: list[str] | None = None,
        branch_id: str | None = None,
        witness_kind: str = "deterministic_test",
        independence_group: str = "braind_verify_command",
        timeout_s: float = 60.0,
        actor: str = "braind_verifier",
    ) -> dict[str, Any]:
        """Execute a deterministic verification command inside `braind` and directly mint an unforgeable witness.

        Prevents agents from self-reporting fake `deterministic_compute` witnesses by running the
        command server-side (`shell=False`), recording real exit code + truncated stdout/stderr +
        SHA-256 digest + git HEAD / watched-file SHA-256 fingerprints, and persisting the witness
        with `provenance="server_executed"`.
        """
        verdict_obj = run_deterministic_command(argv, cwd=cwd, timeout_s=timeout_s)
        fingerprint = capture_code_fingerprint(repo_root=cwd, watch_paths=watch_paths)
        output_digest = hashlib.sha256(
            json.dumps(
                {
                    "argv": argv,
                    "cwd": cwd,
                    "verdict": verdict_obj.verdict,
                    "evidence": verdict_obj.evidence,
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()

        payload = {
            "provenance": "server_executed",
            "command": argv,
            "cwd": cwd,
            "verdict": verdict_obj.verdict,
            "reasons": verdict_obj.reasons,
            "evidence": verdict_obj.evidence,
            "command_sha256": verdict_obj.input_sha256,
            "execution_sha256": output_digest,
        }

        submitted = self.submit_witness(
            WitnessSubmitInput(
                goal_id=goal_id,
                obligation_id=obligation_id,
                branch_id=branch_id,
                witness_kind=witness_kind,
                verdict=verdict_obj.verdict,
                confidence=verdict_obj.confidence,
                confidence_basis="deterministic_compute",
                independence_group=independence_group,
                source_artifact_id=f"cmd:{output_digest[:16]}",
                payload=payload,
                code_fingerprint=fingerprint,
                actor=actor,
            )
        )
        return {
            **submitted,
            "provenance": "server_executed",
            "command": argv,
            "returncode": verdict_obj.evidence.get("returncode"),
            "stdout_tail": verdict_obj.evidence.get("stdout_tail", ""),
            "stderr_tail": verdict_obj.evidence.get("stderr_tail", ""),
            "code_fingerprint": fingerprint,
        }

    def check_code_staleness(
        self,
        goal_id: str,
        *,
        actor: str = "staleness_guard",
    ) -> dict[str, Any]:
        """Inspect code fingerprints on verifying witnesses; downgrade discharged obligations whose watched files changed.

        An obligation is downgraded (`discharged -> eligible`, `proof_status -> partial`) ONLY if
        it has at least one fingerprinted verified witness that is now stale AND no other verified
        witness for that obligation remains non-stale with a valid current fingerprint.
        """
        now = utcnow_iso()
        stale_witness_ids: list[str] = []
        downgraded_obligations: list[dict[str, Any]] = []

        with self.store.transaction() as conn:
            goal = conn.execute("SELECT * FROM goals WHERE goal_id = ?", (goal_id,)).fetchone()
            if goal is None:
                raise PLRError("GOAL_NOT_FOUND", f"Unknown goal_id: {goal_id}")

            discharged_obls = conn.execute(
                """
                SELECT obligation_id, title, status, proof_status
                FROM obligations
                WHERE goal_id = ? AND status = 'discharged'
                """,
                (goal_id,),
            ).fetchall()

            for obl in discharged_obls:
                oid = obl["obligation_id"]
                wits = conn.execute(
                    """
                    SELECT witness_id, code_fingerprint_json, created_at
                    FROM witnesses
                    WHERE obligation_id = ? AND verdict = 'verified'
                    ORDER BY created_at DESC
                    """,
                    (oid,),
                ).fetchall()
                fingerprinted = [w for w in wits if w["code_fingerprint_json"]]
                if not fingerprinted:
                    continue

                obl_stale_reasons: list[str] = []
                obl_stale_wits: list[str] = []
                has_fresh_fingerprinted = False
                for w in fingerprinted:
                    try:
                        fp = json.loads(w["code_fingerprint_json"])
                    except (ValueError, TypeError):
                        continue
                    check = evaluate_fingerprint_staleness(fp)
                    if check["stale"]:
                        obl_stale_wits.append(w["witness_id"])
                        stale_witness_ids.append(w["witness_id"])
                        obl_stale_reasons.extend(check["reasons"])
                    else:
                        has_fresh_fingerprinted = True

                if obl_stale_wits and not has_fresh_fingerprinted:
                    unique_reasons = sorted(set(obl_stale_reasons))
                    conn.execute(
                        """
                        UPDATE obligations
                        SET status = 'eligible',
                            proof_status = 'partial',
                            confidence = MIN(confidence, 0.4),
                            updated_at = ?
                        WHERE obligation_id = ?
                        """,
                        (now, oid),
                    )
                    item = {
                        "obligation_id": oid,
                        "title": obl["title"],
                        "stale_witness_ids": obl_stale_wits,
                        "reasons": unique_reasons,
                    }
                    downgraded_obligations.append(item)
                    self.store.append_event(
                        conn,
                        project_id=goal["project_id"],
                        thread_id=goal["thread_id"],
                        goal_id=goal_id,
                        event_type="witness_stale_code_changed",
                        actor=actor,
                        payload=item,
                    )

        return {
            "goal_id": goal_id,
            "stale_witness_count": len(stale_witness_ids),
            "stale_witness_ids": stale_witness_ids,
            "downgraded_obligations": downgraded_obligations,
        }

    # ------------------------------------------------------------------
    # Obligation-Local Repair (invalidates target + dependents ONLY)
    # ------------------------------------------------------------------

    def repair_obligation(
        self,
        *,
        goal_id: str,
        obligation_id: str,
        reason: str,
        actor: str = "boss",
    ) -> dict[str, Any]:
        """Reset ONLY `obligation_id` and its downstream dependents; unrelated discharged siblings stay intact."""
        now = utcnow_iso()
        with self.store.transaction() as conn:
            goal = conn.execute("SELECT * FROM goals WHERE goal_id = ?", (goal_id,)).fetchone()
            if goal is None:
                raise PLRError("GOAL_NOT_FOUND", f"Unknown goal_id: {goal_id}")
            target = conn.execute(
                "SELECT obligation_id FROM obligations WHERE obligation_id = ? AND goal_id = ?",
                (obligation_id, goal_id),
            ).fetchone()
            if target is None:
                raise PLRError("OBLIGATION_NOT_FOUND", f"Unknown obligation {obligation_id}")
            if goal["status"] == "paused":
                conn.execute(
                    "UPDATE goals SET status = 'active', updated_at = ? WHERE goal_id = ? AND status = 'paused'",
                    (now, goal_id),
                )

            edges = conn.execute(
                """
                SELECT from_id, to_id, edge_kind FROM obligation_edges
                WHERE from_id IN (SELECT obligation_id FROM obligations WHERE goal_id = ?)
                """,
                (goal_id,),
            ).fetchall()

            # Build dependent graph:
            # - A `requires` B means A depends on B (so B failing invalidates A)
            # - A `precedes` B means B depends on A (so A failing invalidates B)
            # - A `refines` B means B depends on A
            dependents: dict[str, list[str]] = {}
            for e in edges:
                if e["edge_kind"] == "requires":
                    dependents.setdefault(e["to_id"], []).append(e["from_id"])
                elif e["edge_kind"] in ("precedes", "refines", "derived_from"):
                    dependents.setdefault(e["from_id"], []).append(e["to_id"])

            affected: list[str] = []
            visited: set[str] = set()
            q = deque([obligation_id])
            while q:
                cur = q.popleft()
                if cur in visited:
                    continue
                visited.add(cur)
                affected.append(cur)
                for dep in dependents.get(cur, []):
                    if dep not in visited:
                        q.append(dep)

            for oid in affected:
                conn.execute(
                    """
                    UPDATE obligations
                    SET status = 'eligible', proof_status = 'unverified',
                        confidence = 0.0, confidence_basis = NULL, updated_at = ?
                    WHERE obligation_id = ?
                    """,
                    (now, oid),
                )
                conn.execute(
                    """
                    UPDATE branches
                    SET manifold = 'lfl', dead_end_reason = ?, updated_at = ?
                    WHERE goal_id = ? AND obligation_id = ? AND manifold = 'pml'
                    """,
                    (f"obligation_repaired:{reason}", now, goal_id, oid),
                )

            preserved_discharged = [
                r["obligation_id"]
                for r in conn.execute(
                    "SELECT obligation_id FROM obligations WHERE goal_id = ? AND status = 'discharged'",
                    (goal_id,),
                ).fetchall()
            ]

            self.store.append_event(
                conn,
                project_id=goal["project_id"],
                thread_id=goal["thread_id"],
                goal_id=goal_id,
                event_type="obligation_repaired",
                actor=actor,
                payload={
                    "root_obligation_id": obligation_id,
                    "reset_obligation_ids": affected,
                    "preserved_discharged_ids": preserved_discharged,
                    "reason": reason,
                },
            )

        return {
            "goal_id": goal_id,
            "reset_obligation_ids": affected,
            "preserved_discharged_ids": preserved_discharged,
        }

    # ------------------------------------------------------------------
    # Goal State & Honest Closure (Publish Gate)
    # ------------------------------------------------------------------

    def get_goal_state(self, goal_id: str) -> dict[str, Any]:
        with self.store.readonly() as conn:
            goal = conn.execute("SELECT * FROM goals WHERE goal_id = ?", (goal_id,)).fetchone()
            if goal is None:
                raise PLRError("GOAL_NOT_FOUND", f"Unknown goal_id: {goal_id}")
            obligations = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM obligations WHERE goal_id = ? ORDER BY created_at ASC", (goal_id,)
                ).fetchall()
            ]
            edges = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT from_id, to_id, edge_kind FROM obligation_edges
                    WHERE from_id IN (SELECT obligation_id FROM obligations WHERE goal_id = ?)
                    """,
                    (goal_id,),
                ).fetchall()
            ]
            branches = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM branches WHERE goal_id = ? ORDER BY manifold ASC, score_sb DESC", (goal_id,)
                ).fetchall()
            ]
            nml_walls = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT * FROM nml_walls
                    WHERE active = 1 AND project_id = ? AND (goal_id IS NULL OR goal_id = ?)
                    """,
                    (goal["project_id"], goal_id),
                ).fetchall()
            ]
            witnesses = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM witnesses WHERE goal_id = ? ORDER BY created_at ASC", (goal_id,)
                ).fetchall()
            ]
        return {
            "goal": dict(goal),
            "obligations": obligations,
            "edges": edges,
            "branches": branches,
            "nml_walls": nml_walls,
            "witnesses": witnesses,
        }

    def close_goal(
        self,
        goal_id: str,
        *,
        scope_statement: str = "",
        what_breaks_it: str = "",
        next_intervention: str = "",
        next_observable_result: str = "",
        actor: str = "agent",
    ) -> dict[str, Any]:
        staleness_report = self.check_code_staleness(goal_id, actor=actor)
        state = self.get_goal_state(goal_id)
        decision = evaluate_publish_gate(
            state,
            scope_statement=scope_statement,
            what_breaks_it=what_breaks_it,
            next_intervention=next_intervention,
            next_observable_result=next_observable_result,
        )
        if staleness_report["downgraded_obligations"]:
            decision["stale_obligations_downgraded"] = staleness_report["downgraded_obligations"]
        now = utcnow_iso()
        goal_status = "closed" if decision["outcome"] in ("verified_conclusion", "derived_contradiction", "no_path") else "paused"
        with self.store.transaction() as conn:
            conn.execute(
                """
                UPDATE goals
                SET status = ?, terminal_outcome = ?, closure_json = ?, updated_at = ?
                WHERE goal_id = ?
                """,
                (goal_status, decision["outcome"], json.dumps(decision, sort_keys=True), now, goal_id),
            )
            self.store.append_event(
                conn,
                project_id=state["goal"]["project_id"],
                thread_id=state["goal"]["thread_id"],
                goal_id=goal_id,
                event_type="goal_closed",
                actor=actor,
                payload={
                    "outcome": decision["outcome"],
                    "confidence": decision.get("confidence", 0.0),
                    "publishable": decision["outcome"] == "verified_conclusion",
                },
            )
        return decision
