"""Dynamic Reasoning Tree-Grid & Timeline Scrubber generator over `BrainStore`.

Reads live goals, obligations, DAG edges, PML/LFL branches, Hard/Soft NML walls,
Portals, deterministic witnesses, critic audits, and `run_events` from SQLite and
emits both a structured JSON graph and a zero-dependency interactive HTML explorer.

Every node surfaces *why* that hypothesis/direction was chosen (`why_chosen`):
- Explicit `rationale` stored on `obligations` / `branches` (v1.1.0+)
- Refinement `reason` from `plr_obligation_refine` events
- Automatic provenance synthesis from PLR operator, top `S_b` score drivers,
  parent obligation/branch, and preceding NML walls / LFL dead ends.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from braind.db.store import BrainStore

_OPERATOR_MEANINGS: dict[str, str] = {
    "FORWARD": "Direct forward derivation from current verified premises",
    "INVERSE": "Worked backward from the target obligation to expose required preconditions",
    "COMPOSITION": "Composed two partial mechanisms or lemmas into a unified candidate",
    "CONTRAPOSITIVE": "Contrapositive reformulation turning sufficiency into a falsifiable necessary condition",
    "CONSTRAINT": "Tightened or isolated a binding constraint to test what survives it",
    "LIMIT": "Probed the asymptotic or extremal limit where current barriers saturate",
    "BIFURCATION": "Split the space across a critical regime boundary to separate distinct behaviors",
    "NORMALIZATION": "Normalized scale/coordinates to expose dimensionless invariants",
    "DIMENSIONAL_REDUCTION": "Projected onto a lower-dimensional sub-family as a cheap kill-test",
    "INVARIANT": "Searched for a conserved quantity or monotonic floor across adversarial cases",
    "SYMMETRY": "Exploited structural symmetry to collapse redundant degrees of freedom",
    "DUALITY": "Dualized the representation to unlock sharper bounds or dual-lattice views",
    "ANALOGY": "Cross-domain analogy hypothesis motivated by structural correspondence or Portal transfer",
    "LOOP_CLOSURE": "Closed a self-consistent feedback loop linking earlier lemmas back to the gate",
    "FIXED_POINT": "Searched for an extremal fixed point where the operator stabilizes",
    "CONTRACTION": "Tested whether an iterative step strictly contracts the remaining gap",
    "EXHAUSTION": "Exhaustively scanned a bounded regime to verify or refute candidate counterexamples",
    "DIAGONALIZATION": "Constructed a diagonal/self-referential adversarial distribution to expose a ceiling",
    "GENERATING_FUNCTION": "Encoded combinatorial counts into an analytic generating function",
    "RECURSIVE_DECOMPOSITION": "Recursively decomposed a blocked obligation into smaller self-similar sub-problems",
    "COMPUTE": "Direct deterministic computation / numerical stress-test to settle the claim empirically",
}


def _truncate(text: str, max_len: int) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= max_len:
        return clean
    return clean[: max(1, max_len - 1)].rstrip() + "…"


_OPERATOR_SHORT: dict[str, str] = {
    "RECURSIVE_DECOMPOSITION": "RECURSIVE_DEC",
    "DIMENSIONAL_REDUCTION": "DIM_REDUCTION",
    "GENERATING_FUNCTION": "GEN_FUNC",
    "CONTRAPOSITIVE": "CONTRAPOS",
    "DIAGONALIZATION": "DIAGONALIZE",
    "NORMALIZATION": "NORMALIZE",
}


def _short_op(op: str) -> str:
    return _OPERATOR_SHORT.get(op, _truncate(op, 13))


def _short_title(text: str, max_len: int = 21) -> str:
    clean = " ".join(str(text or "").split())
    # Drop verbose parentheticals only if too long
    if len(clean) <= max_len:
        return clean
    no_paren = re.sub(r"\s*\([^)]*\)", "", clean).strip()
    if len(no_paren) <= max_len:
        return no_paren
    return _truncate(no_paren, max_len)


def _format_score_drivers(score_json: str, score_sb: float) -> tuple[str, list[str]]:
    try:
        comp = json.loads(score_json) if score_json else {}
    except (ValueError, TypeError):
        comp = {}
    if not isinstance(comp, dict) or not comp:
        return f"S_b={score_sb:.2f}", [f"S_b {score_sb:.2f}"]

    pos_keys = [
        ("explanatory_gain", "explanatory gain"),
        ("invariant_support", "invariant support"),
        ("falsifiability", "falsifiability"),
        ("novelty", "novelty"),
        ("coherence", "coherence"),
        ("convergence", "convergence"),
        ("reusability", "reusability"),
    ]
    ranked = sorted(
        ((label, float(comp.get(k, 0.0))) for k, label in pos_keys if k in comp),
        key=lambda kv: kv[1],
        reverse=True,
    )
    top = [f"{lbl} ({val:.2f})" for lbl, val in ranked[:2] if val > 0]
    cost = float(comp.get("cost", 0.0))
    risk = float(comp.get("contradiction_risk", 0.0))
    summary = f"Scored S_b={score_sb:.2f}"
    if top:
        summary += f" led by {' & '.join(top)}"
    if cost <= 0.35:
        summary += f" at low test cost ({cost:.2f})"
    if risk >= 0.5:
        summary += f" (high falsification risk {risk:.2f})"
    badges = [f"S_b {score_sb:.2f}"]
    if ranked and ranked[0][1] > 0:
        badges.append(f"top: {ranked[0][0]} {ranked[0][1]:.2f}")
    return summary + ".", badges


def _summarize_witness_payload(payload_json: str) -> str:
    try:
        payload = json.loads(payload_json) if payload_json else {}
    except (ValueError, TypeError):
        return _truncate(payload_json, 220)
    if not isinstance(payload, dict) or not payload:
        return "Deterministic witness submitted."
    # Prefer human-readable summary fields if present
    for key in ("summary", "result", "verdict_summary", "finding", "message", "notes"):
        if key in payload and payload[key]:
            return _truncate(str(payload[key]), 240)
    parts: list[str] = []
    for k, v in list(payload.items())[:6]:
        if isinstance(v, (dict, list)):
            sval = json.dumps(v, sort_keys=True)
            if len(sval) > 64:
                sval = _truncate(sval, 64)
            parts.append(f"{k}={sval}")
        else:
            parts.append(f"{k}={v}")
    return _truncate("; ".join(parts), 240)


def _resolve_goal(
    store: BrainStore,
    *,
    project_id: str | None = None,
    goal_id: str | None = None,
) -> dict[str, Any]:
    with store.readonly() as conn:
        if goal_id:
            row = conn.execute("SELECT * FROM goals WHERE goal_id = ?", (goal_id,)).fetchone()
            if row is None:
                raise ValueError(f"Unknown goal_id: {goal_id}")
            return dict(row)
        if project_id:
            row = conn.execute(
                """
                SELECT * FROM goals
                WHERE project_id = ?
                ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END,
                         updated_at DESC
                LIMIT 1
                """,
                (project_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"No goals found for project_id: {project_id}")
            return dict(row)
        row = conn.execute(
            """
            SELECT * FROM goals
            ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END,
                     updated_at DESC
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            raise ValueError("No goals found in LATTICE-BRAIN store")
        return dict(row)


def build_reasoning_tree_data(
    store: BrainStore,
    *,
    project_id: str | None = None,
    goal_id: str | None = None,
) -> dict[str, Any]:
    """Assemble a chronological 4-column Tree-Grid graph + scrubber steps from `BrainStore`."""
    goal = _resolve_goal(store, project_id=project_id, goal_id=goal_id)
    gid = goal["goal_id"]
    pid = goal["project_id"]

    with store.readonly() as conn:
        obligations = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM obligations WHERE goal_id = ? ORDER BY created_at ASC, obligation_id ASC",
                (gid,),
            ).fetchall()
        ]
        obl_edges = [
            dict(r)
            for r in conn.execute(
                """
                SELECT from_id, to_id, edge_kind FROM obligation_edges
                WHERE from_id IN (SELECT obligation_id FROM obligations WHERE goal_id = ?)
                """,
                (gid,),
            ).fetchall()
        ]
        branches = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM branches WHERE goal_id = ? ORDER BY created_at ASC, branch_id ASC",
                (gid,),
            ).fetchall()
        ]
        walls = [
            dict(r)
            for r in conn.execute(
                """
                SELECT * FROM nml_walls
                WHERE active = 1 AND project_id = ? AND (goal_id IS NULL OR goal_id = ?)
                ORDER BY created_at ASC, wall_id ASC
                """,
                (pid, gid),
            ).fetchall()
        ]
        portals = [
            dict(r)
            for r in conn.execute(
                """
                SELECT * FROM portals
                WHERE goal_id = ? OR (goal_id IS NULL AND project_id = ?)
                ORDER BY created_at ASC, portal_id ASC
                """,
                (gid, pid),
            ).fetchall()
        ]
        witnesses = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM witnesses WHERE goal_id = ? ORDER BY created_at ASC, witness_id ASC",
                (gid,),
            ).fetchall()
        ]
        events = [
            {
                **dict(r),
                "payload": json.loads(r["payload_json"]),
            }
            for r in conn.execute(
                "SELECT * FROM run_events WHERE goal_id = ? ORDER BY seq ASC",
                (gid,),
            ).fetchall()
        ]

    # Map refinement reasons & revisions by obligation_id from `run_events`
    obl_revision: dict[str, int] = {}
    obl_refine_reason: dict[str, str] = {}
    obl_refine_parent: dict[str, str] = {}
    obl_actor: dict[str, str] = {}
    wall_actor: dict[str, str] = {}
    wall_demoted: dict[str, list[str]] = {}
    branch_actor: dict[str, str] = {}
    witness_actor: dict[str, str] = {}
    initial_compile_actor = "agent"

    for evt in events:
        et = evt["event_type"]
        pl = evt["payload"]
        if et == "goal_compiled":
            if pl.get("action") == "obligation_refined":
                rev = int(pl.get("goal_revision", 2))
                reason = str(pl.get("reason") or "").strip()
                parent_oid = str(pl.get("parent_obligation_id") or "")
                for oid in (pl.get("added_obligations") or {}).values():
                    obl_revision[oid] = rev
                    obl_actor[oid] = evt["actor"]
                    if reason:
                        obl_refine_reason[oid] = reason
                    if parent_oid:
                        obl_refine_parent[oid] = parent_oid
            else:
                initial_compile_actor = evt["actor"]
        elif et == "nml_added":
            wid = pl.get("wall_id")
            if wid:
                wall_actor[wid] = evt["actor"]
                wall_demoted[wid] = list(pl.get("demoted_branches") or [])
        elif et in ("branch_created", "branch_demoted_lfl", "branch_rejected_nml", "branch_pruned_dominated"):
            bid = pl.get("branch_id")
            if bid:
                branch_actor[bid] = evt["actor"]
        elif et == "witness_submitted":
            wid = pl.get("witness_id")
            if wid:
                witness_actor[wid] = evt["actor"]

    witnesses_by_obl: dict[str, list[dict[str, Any]]] = {}
    critic_witnesses: list[dict[str, Any]] = []
    for w in witnesses:
        witnesses_by_obl.setdefault(w["obligation_id"], []).append(w)
        if w["witness_kind"] == "critic_review":
            critic_witnesses.append(w)

    obl_by_id = {o["obligation_id"]: o for o in obligations}
    branch_by_id = {b["branch_id"]: b for b in branches}

    # Separate baseline walls (created at compile time, no `nml_added` event) vs mid-run walls
    baseline_walls: list[dict[str, Any]] = []
    midrun_walls: list[dict[str, Any]] = []
    for w in walls:
        if w["wall_id"] in wall_actor or w["created_at"] > goal["created_at"]:
            midrun_walls.append(w)
        else:
            baseline_walls.append(w)

    # Identify any obligation discharged purely by a critic_review so it displays cleanly in Col 3
    critic_obl_ids = {
        w["obligation_id"]
        for w in critic_witnesses
        if w["obligation_id"] and len(witnesses_by_obl.get(w["obligation_id"], [])) == 1
    }

    # Build raw timeline items (each item corresponds to a visual node)
    raw_nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    goal_kind = "discharged" if goal.get("terminal_outcome") == "verified_conclusion" else "open"
    closure_meta: dict[str, Any] = {}
    if goal.get("closure_json"):
        try:
            closure_meta = json.loads(goal["closure_json"])
        except (ValueError, TypeError):
            closure_meta = {}

    # 1. Goal root node (Col 0)
    raw_nodes.append(
        {
            "id": f"goal:{gid}",
            "col": 0,
            "ts": goal["created_at"],
            "rev": 1,
            "kind": goal_kind,
            "round": "Start",
            "actor": initial_compile_actor,
            "refId": gid,
            "title": _short_title(goal["title"], 20),
            "full_title": goal["title"],
            "sub": _truncate(f"{len(obligations)} obls · {len(walls)} walls", 22),
            "why_chosen": (
                f"Anchored to binding constraint '{goal['binding_constraint']}' with minimal floor "
                f"\"{goal['minimal_floor']}\" so every downstream hypothesis is tested against one explicit "
                f"cheapest kill-test before scaling up."
            ),
            "why_badges": [goal["binding_constraint"], f"theta={goal['publish_threshold']:.2f}"],
            "action": goal["goal_text"],
            "evidence": f"Cheapest kill-test: {goal['cheapest_kill_test']}",
            "impact": f"Compiled goal rev 1 -> rev {goal['revision']} ({len(obligations)} obligations, {len(baseline_walls)} baseline walls).",
            "_category": "goal",
            "_is_discharged": False,
            "_is_wall": False,
            "_is_lfl": False,
            "_is_portal": False,
        }
    )

    # 2. Baseline NML walls (Col 0)
    for idx, w in enumerate(baseline_walls):
        nid = f"wall:{w['wall_id']}"
        raw_nodes.append(
            {
                "id": nid,
                "col": 0,
                "ts": w["created_at"],
                "rev": 1,
                "kind": "wall",
                "round": "Start",
                "actor": w.get("provenance") or "operator",
                "refId": w["wall_id"],
                "title": _short_title(w["statement"], 20),
                "full_title": w["statement"],
                "sub": _truncate(f"{w['severity'].upper()} NML · baseline", 22),
                "why_chosen": (
                    f"Locked up-front ({w['provenance']}) as a Hard NML pre-filter so branches violating "
                    f"known impossibilities or operator boundaries are rejected before scoring."
                ),
                "why_badges": [f"{w['severity']} wall", w["provenance"]],
                "action": w["statement"],
                "evidence": f"Match tokens: {', '.join(json.loads(w['match_tokens_json'])[:8]) or 'explicit ID match'}.",
                "impact": "Pre-filters every candidate branch across all revisions; indestructible in context compaction.",
                "_category": "wall",
                "_is_discharged": False,
                "_is_wall": w["severity"] == "hard",
                "_is_lfl": False,
                "_is_portal": False,
                "_wall_id": w["wall_id"],
            }
        )
        edges.append({"from": f"goal:{gid}", "to": nid, "style": "wall"})

    # Helper: find most recent preceding LFL / Wall before a timestamp to explain pivots
    def _preceding_pivot_context(ts: str) -> str:
        prior_walls = [w for w in midrun_walls if w["created_at"] < ts]
        prior_lfls = [b for b in branches if b["manifold"] == "lfl" and b["created_at"] < ts]
        bits: list[str] = []
        if prior_walls:
            pw = prior_walls[-1]
            bits.append(f"Hard NML wall [{pw['wall_id']}] (\"{_truncate(pw['statement'], 90)}\")")
        if prior_lfls:
            pl = prior_lfls[-1]
            bits.append(f"LFL dead end [{pl['branch_id']}] (\"{_truncate(pl['hypothesis'], 80)}\")")
        if not bits:
            return ""
        return " Pivoted after hitting " + " and ".join(bits) + "."

    # 3. Obligations (Col 1, except pure critic-review obligations which go to Col 3)
    obl_node_id: dict[str, str] = {}
    prereq_map: dict[str, list[str]] = {}
    for e in obl_edges:
        if e["edge_kind"] in ("requires", "precedes"):
            prereq_map.setdefault(e["to_id"], []).append(e["from_id"])

    # Compute topological depth along `requires` / `precedes` so same-timestamp obligations order logically
    topo_depth_cache: dict[str, int] = {}

    def _topo_depth(oid: str, seen: set[str] | None = None) -> int:
        if oid in topo_depth_cache:
            return topo_depth_cache[oid]
        seen = seen or set()
        if oid in seen:
            return 0
        seen.add(oid)
        parents = prereq_map.get(oid, [])
        d = 0 if not parents else 1 + max(_topo_depth(p, seen) for p in parents)
        topo_depth_cache[oid] = d
        return d

    for o in obligations:
        oid = o["obligation_id"]
        if oid in critic_obl_ids:
            continue
        rev = obl_revision.get(oid, 1)
        wits = witnesses_by_obl.get(oid, [])
        latest_wit = wits[-1] if wits else None
        sat = {}
        try:
            sat = json.loads(o["satisfaction_spec_json"])
        except (ValueError, TypeError):
            sat = {}

        st_kind = "discharged" if o["status"] == "discharged" else ("lfl" if o["status"] == "failed" else "open")
        nid = f"obl:{oid}"
        obl_node_id[oid] = nid

        explicit_rat = str(o.get("rationale") or "").strip()
        refine_reason = obl_refine_reason.get(oid, "")
        prereqs = [obl_by_id[p]["title"] for p in prereq_map.get(oid, []) if p in obl_by_id]

        if explicit_rat:
            why_text = explicit_rat
            why_badges = ["explicit rationale", f"rev {rev}"]
        elif refine_reason:
            why_text = f"Spawned in rev {rev} refinement because: {refine_reason}"
            why_badges = ["refinement pivot", f"rev {rev}"]
        else:
            why_parts = []
            if prereqs:
                why_parts.append(f"Unlocked after establishing \"{_truncate(prereqs[0], 70)}\".")
            else:
                why_parts.append(f"Selected as a rev {rev} {o['criticality']}-criticality obligation for '{goal['binding_constraint']}'.")
            if sat.get("description"):
                why_parts.append(f"Targets: {_truncate(sat['description'], 130)}.")
            why_parts.append(_preceding_pivot_context(o["created_at"]).strip())
            why_text = " ".join(p for p in why_parts if p)
            why_badges = [o["criticality"], f"rev {rev}"]

        if latest_wit:
            ev_text = (
                f"[{latest_wit['witness_kind']} · {latest_wit['verdict']} · conf={latest_wit['confidence']:.2f} "
                f"({latest_wit['confidence_basis']})] {_summarize_witness_payload(latest_wit['payload_json'])}"
            )
            # Timeline timestamp: when discharged if resolved, else creation time
            ts_order = latest_wit["created_at"]
        else:
            ev_text = f"Falsification / kill condition: {o['falsification_condition']}"
            # Open target gates sort after discharged siblings of the same revision
            ts_order = goal["updated_at"]

        sub_txt = _truncate(
            f"rev {rev} · conf {o['confidence']:.2f}"
            if o["status"] == "discharged"
            else f"rev {rev} · {o['status']}",
            22,
        )
        raw_nodes.append(
            {
                "id": nid,
                "col": 1,
                "ts": ts_order,
                "rev": rev,
                "kind": st_kind,
                "round": f"Rev {rev}",
                "actor": obl_actor.get(oid) or (witness_actor.get(latest_wit["witness_id"], "verifier") if latest_wit else initial_compile_actor),
                "refId": oid,
                "title": _short_title(o["title"], 20),
                "full_title": o["title"],
                "sub": sub_txt,
                "why_chosen": why_text,
                "why_badges": why_badges,
                "action": f"{o['title']} — {sat.get('description') or o['falsification_condition']}",
                "evidence": ev_text,
                "impact": (
                    f"Discharged ({o['proof_status']}, confidence {o['confidence']:.2f}); feeds downstream DAG gates."
                    if o["status"] == "discharged"
                    else f"Currently {o['status']} ({o['proof_status']}); blocks Publish Gate until verified >= {goal['publish_threshold']:.2f}."
                ),
                "_category": "obligation",
                "_topo": _topo_depth(oid),
                "_is_discharged": o["status"] == "discharged",
                "_is_wall": False,
                "_is_lfl": False,
                "_is_portal": False,
                "_obl_id": oid,
            }
        )

    # Obligation DAG edges
    has_incoming_col1: set[str] = set()
    for e in obl_edges:
        src = obl_node_id.get(e["from_id"])
        dst = obl_node_id.get(e["to_id"])
        if not src or not dst:
            continue
        if e["edge_kind"] == "refines":
            # Child refines parent: show causal flow parent -> child unless parent is still open target
            parent_o = obl_by_id.get(e["to_id"])
            if parent_o and parent_o["status"] != "discharged":
                # Keep child flowing into parent gate visually
                edges.append({"from": src, "to": dst, "style": "ok"})
                has_incoming_col1.add(dst)
            else:
                edges.append({"from": dst, "to": src, "style": "ok"})
                has_incoming_col1.add(src)
        else:
            edges.append({"from": src, "to": dst, "style": "ok"})
            has_incoming_col1.add(dst)

    # Connect root Col-1 obligations to goal root
    first_col1 = [n["id"] for n in raw_nodes if n["col"] == 1 and n["id"] not in has_incoming_col1]
    for nid in first_col1[:3]:
        edges.append({"from": f"goal:{gid}", "to": nid, "style": "ok"})
    if not first_col1:
        col1_nodes = [n["id"] for n in raw_nodes if n["col"] == 1]
        if col1_nodes:
            edges.append({"from": f"goal:{gid}", "to": col1_nodes[0], "style": "ok"})

    # 4. Branches (PML -> Col 1, LFL -> Col 2)
    branch_node_id: dict[str, str] = {}
    for b in branches:
        bid = b["branch_id"]
        is_lfl = b["manifold"] == "lfl"
        nid = f"br:{bid}"
        branch_node_id[bid] = nid
        op = b["operator"]
        op_meaning = _OPERATOR_MEANINGS.get(op, f"Applied PLR operator {op}")
        score_summary, score_badges = _format_score_drivers(b["score_components_json"], float(b["score_sb"]))
        explicit_rat = str(b.get("rationale") or "").strip()

        parent_ref = ""
        if b.get("parent_branch_id") and b["parent_branch_id"] in branch_by_id:
            parent_ref = f" Forked from [{b['parent_branch_id']}] (\"{_truncate(branch_by_id[b['parent_branch_id']]['hypothesis'], 70)}\")."
        elif b.get("obligation_id") and b["obligation_id"] in obl_by_id:
            parent_ref = f" Targeted obligation \"{_truncate(obl_by_id[b['obligation_id']]['title'], 75)}\"."

        if explicit_rat:
            why_text = f"{explicit_rat} ({op}; {score_summary})"
            why_badges = [op, "explicit rationale", *score_badges]
        else:
            pivot_ctx = _preceding_pivot_context(b["created_at"])
            why_text = f"{op_meaning}.{parent_ref} {score_summary}{pivot_ctx}".strip()
            why_badges = [op, *score_badges]

        rev = obl_revision.get(b.get("obligation_id") or "", 1)
        raw_nodes.append(
            {
                "id": nid,
                "col": 2 if is_lfl else 1,
                "ts": b["created_at"],
                "rev": rev,
                "kind": "lfl" if is_lfl else "discharged",
                "round": f"Rev {rev}",
                "actor": branch_actor.get(bid, "agent"),
                "refId": bid,
                "title": _short_title(("LFL: " if is_lfl else "PML: ") + b["hypothesis"], 20),
                "full_title": ("LFL Dead End: " if is_lfl else "PML Candidate: ") + b["hypothesis"],
                "sub": _truncate(f"{_short_op(op)} · S_b={float(b['score_sb']):.2f}", 22),
                "why_chosen": why_text,
                "why_badges": why_badges,
                "action": b["hypothesis"],
                "evidence": (
                    f"Refuted / pruned -> LFL: {b['dead_end_reason'] or b['proof_status']}"
                    if is_lfl
                    else f"Active PML candidate ({b['proof_status']}), S_b={float(b['score_sb']):.3f}."
                ),
                "impact": (
                    "Permanently retained in LFL negative-space memory; structural signature blocks silent retries."
                    if is_lfl
                    else "Retained in PML active manifold for verification or further refinement."
                ),
                "_category": "branch",
                "_is_discharged": False,
                "_is_wall": False,
                "_is_lfl": is_lfl,
                "_is_portal": False,
                "_branch_id": bid,
            }
        )

        # Edge from parent branch or linked obligation
        if b.get("parent_branch_id") and b["parent_branch_id"] in branch_node_id:
            edges.append({"from": branch_node_id[b["parent_branch_id"]], "to": nid, "style": "lfl" if is_lfl else "ok"})
        elif b.get("obligation_id") and b["obligation_id"] in obl_node_id:
            edges.append({"from": obl_node_id[b["obligation_id"]], "to": nid, "style": "lfl" if is_lfl else "ok"})
        else:
            edges.append({"from": f"goal:{gid}", "to": nid, "style": "lfl" if is_lfl else "ok"})

    # 5. Mid-run NML walls (Col 2)
    for w in midrun_walls:
        wid = w["wall_id"]
        nid = f"wall:{wid}"
        # Approximate revision at time of wall creation
        wall_rev = 1
        for evt in events:
            if evt["created_at"] <= w["created_at"] and evt["event_type"] == "goal_compiled":
                wall_rev = max(wall_rev, int(evt["payload"].get("goal_revision", 1)))
        demoted = wall_demoted.get(wid) or []
        raw_nodes.append(
            {
                "id": nid,
                "col": 2,
                "ts": w["created_at"],
                "rev": wall_rev,
                "kind": "wall",
                "round": f"Rev {wall_rev}",
                "actor": wall_actor.get(wid) or w.get("provenance") or "agent",
                "refId": wid,
                "title": _short_title(f"Wall: {w['statement']}", 20),
                "full_title": f"Hard NML Wall: {w['statement']}" if w["severity"] == "hard" else f"Soft NML Wall: {w['statement']}",
                "sub": _truncate(f"{w['severity'].upper()} NML · rev {wall_rev}", 22),
                "why_chosen": (
                    f"Crystallized from empirical/analytic boundary ({w['provenance']}) so future rounds "
                    f"cannot waste budget retrying hypotheses across this proven barrier."
                ),
                "why_badges": [f"{w['severity']} wall", w["provenance"]],
                "action": w["statement"],
                "evidence": (
                    f"Match tokens: {', '.join(json.loads(w['match_tokens_json'])[:8]) or 'explicit ID'}. "
                    + (f"Demoted branches: {', '.join(demoted)}." if demoted else "Pre-filters all subsequent branches.")
                ),
                "impact": "Hard exclusion boundary permanently enforced before branch scoring in every future thread.",
                "_category": "wall",
                "_is_discharged": False,
                "_is_wall": w["severity"] == "hard",
                "_is_lfl": False,
                "_is_portal": False,
                "_wall_id": wid,
            }
        )
        # Connect from nearest preceding Col-1 obligation
        prev_obls = [o for o in obligations if o["obligation_id"] in obl_node_id and o["created_at"] <= w["created_at"]]
        src_id = obl_node_id[prev_obls[-1]["obligation_id"]] if prev_obls else f"goal:{gid}"
        edges.append({"from": src_id, "to": nid, "style": "wall"})

    # 6. Portals (Col 3)
    portal_node_ids: list[str] = []
    for p in portals:
        prtid = p["portal_id"]
        nid = f"portal:{prtid}"
        portal_node_ids.append(nid)
        ep_a = json.loads(p["endpoint_a_json"])
        ep_b = json.loads(p["endpoint_b_json"])
        dom_a = ep_a.get("domain", "Domain A")
        dom_b = ep_b.get("domain", "Domain B")
        raw_nodes.append(
            {
                "id": nid,
                "col": 3,
                "ts": p["created_at"],
                "rev": 1,
                "kind": "portal",
                "round": "Portal",
                "actor": "portal_engine",
                "refId": prtid,
                "title": _short_title(f"Portal: {p['portal_status'].title()}", 20),
                "full_title": f"Portal ({p['portal_status']}): {dom_a} <-> {dom_b}",
                "sub": _truncate(f"n_ind={p['n_independent']} · H={float(p['hardness']):.3f}", 22),
                "why_chosen": (
                    f"Selected cross-domain {p['relation_kind']} from '{dom_a}' to '{dom_b}' to test whether "
                    f"structural invariants transfer past bottlenecks in the source domain (I_RE={float(p['i_re']):.2f})."
                ),
                "why_badges": [p["relation_kind"], f"n_ind={p['n_independent']}", f"H={float(p['hardness']):.3f}"],
                "action": f"{dom_a} <-> {dom_b} ({p['relation_kind']}, direction={p['direction']}).",
                "evidence": (
                    f"Status={p['portal_status']}, parity_ok={bool(p['parity_ok'])}, "
                    f"incidence_ok={bool(p['incidence_ok'])}, delta={float(p['delta']):.4f}, I_RE={float(p['i_re']):.3f}."
                ),
                "impact": "Validates candidate claim transport across domains (still requires target-domain revalidation).",
                "_category": "portal",
                "_is_discharged": False,
                "_is_wall": False,
                "_is_lfl": False,
                "_is_portal": True,
            }
        )
        # Connect from portal-related obligation if any, else nearest preceding obligation
        portal_obls = [
            o for o in obligations if o["obligation_id"] in obl_node_id and "portal" in o["title"].lower()
        ]
        if portal_obls:
            src_id = obl_node_id[portal_obls[0]["obligation_id"]]
        else:
            prev_obls = [o for o in obligations if o["obligation_id"] in obl_node_id and o["created_at"] <= p["created_at"]]
            src_id = obl_node_id[prev_obls[-1]["obligation_id"]] if prev_obls else f"goal:{gid}"
        edges.append({"from": src_id, "to": nid, "style": "portal"})

    # 7. Cross-Model Critic Audits (Col 3)
    critic_node_ids: list[str] = []
    for cw in critic_witnesses:
        wid = cw["witness_id"]
        nid = f"audit:{wid}"
        critic_node_ids.append(nid)
        linked_obl = obl_by_id.get(cw["obligation_id"] or "")
        explicit_rat = str((linked_obl or {}).get("rationale") or "").strip()
        rev = obl_revision.get(cw["obligation_id"] or "", int(goal["revision"]))
        cw_actor = witness_actor.get(wid, "critic")
        raw_nodes.append(
            {
                "id": nid,
                "col": 3,
                "ts": cw["created_at"],
                "rev": rev,
                "kind": "audit",
                "round": "Audit",
                "actor": cw_actor,
                "refId": f"{cw['obligation_id'] or wid}",
                "title": _short_title(f"Critic: {cw_actor}", 20),
                "full_title": f"Cross-Model Critic Audit ({cw_actor})",
                "sub": _truncate(f"{cw['verdict']} · conf {float(cw['confidence']):.2f}", 22),
                "why_chosen": (
                    explicit_rat
                    or f"Dispatched independent cross-model critic ({cw_actor}) to stress-test proofs, "
                    f"catch silent loopholes, and enforce honest closure before checkpointing."
                ),
                "why_badges": ["cross-model critic", cw_actor, cw["confidence_basis"]],
                "action": (linked_obl["title"] if linked_obl else "Independent critic review of claims & evidence."),
                "evidence": _summarize_witness_payload(cw["payload_json"]),
                "impact": (
                    f"Discharged critic obligation with verdict='{cw['verdict']}' (conf={float(cw['confidence']):.2f}) "
                    f"from artifact {cw['source_artifact_id']}."
                ),
                "_category": "audit",
                "_is_discharged": bool(linked_obl and linked_obl["status"] == "discharged" and linked_obl["obligation_id"] in critic_obl_ids),
                "_is_wall": False,
                "_is_lfl": False,
                "_is_portal": False,
            }
        )
        # Connect latest mid-run wall or obligation into audit
        if midrun_walls:
            edges.append({"from": f"wall:{midrun_walls[-1]['wall_id']}", "to": nid, "style": "audit"})
        elif obligations:
            last_col1 = [obl_node_id[o["obligation_id"]] for o in obligations if o["obligation_id"] in obl_node_id]
            if last_col1:
                edges.append({"from": last_col1[-1], "to": nid, "style": "audit"})
        for pnid in portal_node_ids:
            edges.append({"from": pnid, "to": nid, "style": "portal"})

    # 8. Final Verdict / Honest Checkpoint Gate (Col 3)
    discharged_total = sum(1 for o in obligations if o["status"] == "discharged")
    total_obls = len(obligations)
    outcome = goal.get("terminal_outcome") or ("active" if goal["status"] == "active" else "honest_incomplete_checkpoint")
    verdict_kind = "discharged" if outcome == "verified_conclusion" else ("lfl" if outcome in ("derived_contradiction", "no_path") else "open")
    next_int = (closure_meta.get("next_intervention") or {}) if isinstance(closure_meta, dict) else {}
    verdict_title = {
        "verified_conclusion": "Verified Conclusion",
        "derived_contradiction": "Derived Contradiction",
        "no_path": "No Valid Path",
        "honest_incomplete_checkpoint": "Honest Checkpoint",
        "active": "Active Frontier",
    }.get(outcome, outcome)

    verdict_nid = f"verdict:{gid}"
    verdict_ts = goal["updated_at"]
    if raw_nodes:
        max_ts = max(n["ts"] for n in raw_nodes)
        if verdict_ts <= max_ts:
            verdict_ts = max_ts + "~"

    why_verdict = (
        f"Publish Gate evaluated {discharged_total}/{total_obls} discharged obligations against threshold "
        f"theta={goal['publish_threshold']:.2f} with {len(walls)} active NML walls and returned '{outcome}'."
    )
    if next_int.get("intervention"):
        why_verdict += f" Next direction selected: {next_int['intervention']}"

    raw_nodes.append(
        {
            "id": verdict_nid,
            "col": 3,
            "ts": verdict_ts,
            "rev": int(goal["revision"]),
            "kind": verdict_kind,
            "round": "Final",
            "actor": "publish_gate",
            "refId": f"{goal['status']} · rev {goal['revision']}",
            "title": verdict_title,
            "full_title": f"{verdict_title} — {goal['title']}",
            "sub": _truncate(f"{discharged_total}/{total_obls} obls · {outcome.split('_')[0]}", 22),
            "why_chosen": why_verdict,
            "why_badges": [outcome, f"{discharged_total}/{total_obls} discharged"],
            "action": (
                next_int.get("intervention")
                or closure_meta.get("scope_statement")
                or f"Goal is currently '{goal['status']}' ({discharged_total}/{total_obls} obligations discharged)."
            ),
            "evidence": (
                next_int.get("observable_result")
                or f"Active hard walls: {sum(1 for w in walls if w['severity'] == 'hard')}; LFL dead ends: {sum(1 for b in branches if b['manifold'] == 'lfl')}; Portals: {len(portals)}."
            ),
            "impact": (
                "Ready for /lattice-brain takeover or next refinement round without losing any wall or dead end."
                if outcome != "verified_conclusion"
                else "Passed Publish Gate honestly with deterministic verification."
            ),
            "_category": "verdict",
            "_is_discharged": False,
            "_is_wall": False,
            "_is_lfl": False,
            "_is_portal": False,
        }
    )

    if critic_node_ids:
        for cnid in critic_node_ids:
            edges.append({"from": cnid, "to": verdict_nid, "style": "open" if verdict_kind == "open" else "ok"})
    elif portal_node_ids:
        for pnid in portal_node_ids:
            edges.append({"from": pnid, "to": verdict_nid, "style": "portal"})
    if midrun_walls:
        edges.append({"from": f"wall:{midrun_walls[-1]['wall_id']}", "to": verdict_nid, "style": "open" if verdict_kind == "open" else "wall"})
    else:
        col1_all = [n["id"] for n in raw_nodes if n["col"] == 1]
        if col1_all:
            edges.append({"from": col1_all[-1], "to": verdict_nid, "style": "open" if verdict_kind == "open" else "ok"})

    # Sort all nodes chronologically to assign timeline steps (1..N)
    # Keep goal root + baseline walls at step 1 so the initial state is immediately coherent
    step1_ids = {f"goal:{gid}"} | {f"wall:{w['wall_id']}" for w in baseline_walls}
    chronological = sorted(
        raw_nodes,
        key=lambda n: (0 if n["id"] in step1_ids else (2 if n["id"] == verdict_nid else 1), n["ts"], n["col"], n["id"]),
    )

    step_for_node: dict[str, int] = {}
    steps: list[dict[str, Any]] = []
    cur_step = 0
    seen_step1 = False

    cum_dis = 0
    cum_walls = 0
    cum_lfl = 0
    cum_portals = 0
    cum_rev = 1

    kind_color = {
        "discharged": "var(--success, #22c55e)",
        "lfl": "var(--destructive, #ef4444)",
        "wall": "var(--warning, #f59e0b)",
        "portal": "var(--chart-4, var(--info, #a855f7))",
        "audit": "var(--chart-2, var(--primary, #14b8a6))",
        "open": "var(--info, #3b82f6)",
    }

    for n in chronological:
        if n["id"] in step1_ids:
            if not seen_step1:
                cur_step = 1
                seen_step1 = True
                cum_walls += sum(1 for x in chronological if x["id"] in step1_ids and x["_is_wall"])
                steps.append(
                    {
                        "step": 1,
                        "focus": f"goal:{gid}",
                        "dis": 0,
                        "walls": cum_walls,
                        "lfl": 0,
                        "portals": 0,
                        "rev": 1,
                        "color": kind_color[goal_kind],
                        "label": "Start",
                    }
                )
            step_for_node[n["id"]] = 1
            continue

        cur_step += 1
        step_for_node[n["id"]] = cur_step
        if n["_is_discharged"]:
            cum_dis += 1
        if n["_is_wall"]:
            cum_walls += 1
        if n["_is_lfl"]:
            cum_lfl += 1
        if n["_is_portal"]:
            cum_portals += 1
        cum_rev = max(cum_rev, int(n["rev"]))
        steps.append(
            {
                "step": cur_step,
                "focus": n["id"],
                "dis": cum_dis,
                "walls": cum_walls,
                "lfl": cum_lfl,
                "portals": cum_portals,
                "rev": cum_rev,
                "color": kind_color.get(n["kind"], "var(--info, #3b82f6)"),
                "label": n["round"],
            }
        )

    # Dynamic 4-column layout (zero overlaps, centered shorter columns)
    col_buckets: dict[int, list[dict[str, Any]]] = {0: [], 1: [], 2: [], 3: []}
    for n in raw_nodes:
        n["step"] = step_for_node[n["id"]]
        col_buckets[n["col"]].append(n)

    for c in range(4):
        col_buckets[c].sort(key=lambda n: (n["step"], n["ts"], n["id"]))

    node_h_default = 44
    gap_y = 12
    top_pad = 34
    bottom_pad = 20

    col_heights: dict[int, int] = {}
    for c in range(4):
        items = col_buckets[c]
        h_sum = 0
        for item in items:
            item["h"] = 52 if item["_category"] in ("goal", "audit", "verdict") else node_h_default
            h_sum += item["h"]
        if len(items) > 1:
            h_sum += gap_y * (len(items) - 1)
        col_heights[c] = h_sum

    tallest = max(col_heights.values() or [260])
    svg_height = max(320, top_pad + tallest + bottom_pad)

    for c in range(4):
        items = col_buckets[c]
        if not items:
            continue
        extra = max(0, tallest - col_heights[c])
        y = top_pad + (extra // 2 if c in (0, 3) else 0)
        for item in items:
            item["y"] = int(y)
            y += item["h"] + gap_y

    # Finalize edges (deduplicated, with chronological step)
    dedup_edges: list[dict[str, Any]] = []
    seen_e: set[tuple[str, str]] = set()
    for e in edges:
        key = (e["from"], e["to"])
        if key in seen_e or e["from"] == e["to"]:
            continue
        if e["from"] not in step_for_node or e["to"] not in step_for_node:
            continue
        seen_e.add(key)
        dedup_edges.append(
            {
                "from": e["from"],
                "to": e["to"],
                "style": e["style"],
                "step": max(step_for_node[e["from"]], step_for_node[e["to"]]),
            }
        )

    # Quick-jump pills (Start, each revision boundary, Final)
    jumps: list[dict[str, Any]] = [{"label": "Start", "step": 1}]
    seen_revs: set[int] = set()
    for s in steps:
        r = s["rev"]
        if r not in seen_revs and s["step"] > 1 and s["step"] < len(steps):
            seen_revs.add(r)
            jumps.append({"label": f"Rev {r}", "step": s["step"]})
    if len(steps) > 1:
        jumps.append({"label": "Final", "step": len(steps)})
    # Keep jump pills compact (max 6)
    if len(jumps) > 6:
        jumps = [jumps[0], *jumps[1:5], jumps[-1]]

    # Strip internal `_` helper fields from nodes
    clean_nodes = [
        {k: v for k, v in n.items() if not k.startswith("_")}
        for n in raw_nodes
    ]

    # Suggested inline frame height for T3 `html_render`:
    # top scrubber box (~168px) + tree box chrome (~115px + svg_height) + inspector (~250px) + gaps (~48px)
    suggested_height = min(2000, max(540, 560 + svg_height))

    return {
        "project_id": pid,
        "goal_id": gid,
        "goal_title": goal["title"],
        "goal_status": goal["status"],
        "goal_revision": int(goal["revision"]),
        "total_obligations": total_obls,
        "svg_height": svg_height,
        "suggested_height": suggested_height,
        "nodes": clean_nodes,
        "edges": dedup_edges,
        "steps": steps,
        "jumps": jumps,
        "summary": {
            "discharged": discharged_total,
            "total_obligations": total_obls,
            "hard_walls": sum(1 for w in walls if w["severity"] == "hard"),
            "lfl_dead_ends": sum(1 for b in branches if b["manifold"] == "lfl"),
            "portals": len(portals),
            "node_count": len(clean_nodes),
            "edge_count": len(dedup_edges),
            "step_count": len(steps),
        },
    }


def render_reasoning_tree_html(data: dict[str, Any]) -> str:
    """Render a self-contained, T3-theme-compatible interactive HTML tree-grid + scrubber."""
    payload_json = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    svg_h = int(data["svg_height"])
    goal_title_esc = (
        str(data["goal_title"])
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    goal_id_esc = (
        str(data["goal_id"])
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>LATTICE-BRAIN Reasoning Tree — {goal_title_esc}</title>
<style>
  *, *::before, *::after {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    font-family: var(--font-sans, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif);
    color: var(--foreground, #f4f4f5);
    background: transparent;
  }}
  .wrap {{
    width: 100%;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }}
  .box {{
    background: var(--card, #18181b);
    border: 1px solid var(--border, #27272a);
    border-radius: var(--radius, 10px);
    padding: 16px;
  }}
  .bar-top {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 10px;
  }}
  .controls {{
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
  }}
  button {{
    font-family: inherit;
    font-size: 12px;
    font-weight: 500;
    color: var(--foreground, #f4f4f5);
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    border-radius: calc(var(--radius, 10px) - 3px);
    padding: 4px 10px;
    cursor: pointer;
    transition: background 0.15s, border-color 0.15s;
  }}
  button:hover {{
    border-color: var(--ring, #3b82f6);
  }}
  button.active-pill {{
    background: var(--accent-surface, var(--secondary, #27272a));
    border-color: var(--accent, var(--ring, #3b82f6));
    color: var(--foreground, #f4f4f5);
    font-weight: 600;
  }}
  button.play-btn {{
    background: var(--primary, #3b82f6);
    color: var(--primary-foreground, #ffffff);
    border-color: var(--primary, #3b82f6);
    min-width: 62px;
  }}
  .step-badge {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11px;
    color: var(--muted-foreground, #a1a1aa);
    padding: 3px 8px;
    background: var(--code-background, var(--secondary, #111114));
    border-radius: calc(var(--radius, 10px) - 4px);
    border: 1px solid var(--border, #27272a);
  }}
  .round-pills {{
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }}
  .round-pills button {{
    padding: 3px 8px;
    font-size: 11px;
  }}
  .scrubber-row {{
    display: flex;
    flex-direction: column;
    gap: 6px;
    margin-bottom: 10px;
  }}
  input[type="range"] {{
    width: 100%;
    accent-color: var(--primary, #3b82f6);
    cursor: pointer;
    margin: 0;
  }}
  .ticks {{
    display: flex;
    justify-content: space-between;
    padding: 0 6px;
  }}
  .tick-dot {{
    width: 7px;
    height: 7px;
    border-radius: 999px;
    background: var(--border, #3f3f46);
    cursor: pointer;
    transition: transform 0.15s, opacity 0.15s;
  }}
  .tick-dot:hover {{ transform: scale(1.45); }}
  .tick-dot.is-current {{ transform: scale(1.65); outline: 2px solid var(--ring, #3b82f6); outline-offset: 1px; }}
  .metrics {{
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: 8px;
  }}
  .metric {{
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    border-radius: calc(var(--radius, 10px) - 3px);
    padding: 7px 9px;
  }}
  .metric-label {{
    font-size: 10px;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted-foreground, #a1a1aa);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .metric-val {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 14px;
    font-weight: 600;
    margin-top: 2px;
  }}
  .tree-head {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 10px;
  }}
  .tree-title {{
    font-size: 13px;
    font-weight: 600;
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }}
  .goal-code {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11px;
    font-weight: 500;
    color: var(--muted-foreground, #a1a1aa);
    background: var(--code-background, var(--secondary, #111114));
    border: 1px solid var(--border, #27272a);
    border-radius: 5px;
    padding: 1px 6px;
  }}
  .legend {{
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    font-size: 11px;
    color: var(--muted-foreground, #a1a1aa);
  }}
  .leg-item {{
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }}
  .leg-swatch {{
    width: 8px;
    height: 8px;
    border-radius: 2px;
  }}
  .svg-frame {{
    width: 100%;
    height: {svg_h}px;
    overflow-x: auto;
    overflow-y: hidden;
    border: 1px solid var(--border, #27272a);
    border-radius: calc(var(--radius, 10px) - 2px);
    background: var(--code-background, var(--secondary, #111114));
  }}
  svg#tree {{
    display: block;
    width: 100%;
    min-width: 660px;
    height: {svg_h}px;
  }}
  .col-hdr {{
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 0.06em;
    fill: var(--muted-foreground, #a1a1aa);
  }}
  .node-g {{
    cursor: pointer;
    transition: opacity 0.2s;
  }}
  .node-rect {{
    transition: stroke-width 0.15s, fill-opacity 0.2s;
  }}
  .node-g:hover .node-rect {{
    stroke-width: 2;
  }}
  .node-title {{
    font-size: 10.5px;
    font-weight: 600;
    fill: var(--foreground, #f4f4f5);
    pointer-events: none;
  }}
  .node-sub {{
    font-size: 9px;
    font-family: var(--font-mono, ui-monospace, monospace);
    fill: var(--muted-foreground, #a1a1aa);
    pointer-events: none;
  }}
  .inspector-top {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 10px;
  }}
  .insp-title {{
    font-size: 14px;
    font-weight: 600;
  }}
  .insp-tags {{
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    align-items: center;
  }}
  .pill {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 10.5px;
    padding: 2px 7px;
    border-radius: 999px;
    border: 1px solid var(--border, #3f3f46);
    background: var(--secondary, #27272a);
    color: var(--foreground, #f4f4f5);
  }}
  .pill.st-discharged {{ border-color: var(--success, #22c55e); color: var(--success, #22c55e); }}
  .pill.st-lfl {{ border-color: var(--destructive, #ef4444); color: var(--destructive, #ef4444); background: var(--destructive-surface, var(--secondary, #27272a)); }}
  .pill.st-wall {{ border-color: var(--warning, #f59e0b); color: var(--warning, #f59e0b); background: var(--warning-surface, var(--secondary, #27272a)); }}
  .pill.st-portal {{ border-color: var(--chart-4, var(--info, #a855f7)); color: var(--chart-4, var(--info, #a855f7)); }}
  .pill.st-open {{ border-color: var(--info, #3b82f6); color: var(--info, #3b82f6); }}
  .pill.st-audit {{ border-color: var(--chart-2, var(--primary, #14b8a6)); color: var(--chart-2, var(--primary, #14b8a6)); }}
  .why-banner {{
    background: var(--accent-surface, var(--secondary, #27272a));
    border: 1px solid var(--border, #3f3f46);
    border-left: 3px solid var(--primary, #3b82f6);
    border-radius: calc(var(--radius, 10px) - 3px);
    padding: 10px 12px;
    margin-bottom: 10px;
  }}
  .why-head {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    margin-bottom: 5px;
  }}
  .why-head h4 {{
    margin: 0;
    font-size: 10.5px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--primary, #3b82f6);
  }}
  .why-badges {{
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }}
  .why-badge {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 10px;
    padding: 1px 6px;
    border-radius: 4px;
    border: 1px solid var(--border, #3f3f46);
    background: var(--card, #18181b);
    color: var(--muted-foreground, #a1a1aa);
  }}
  .why-banner p {{
    margin: 0;
    font-size: 12.5px;
    line-height: 1.48;
    color: var(--foreground, #f4f4f5);
  }}
  .insp-grid {{
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 10px;
  }}
  .insp-cell {{
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    border-radius: calc(var(--radius, 10px) - 3px);
    padding: 10px;
  }}
  .insp-cell h4 {{
    margin: 0 0 4px 0;
    font-size: 10px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--muted-foreground, #a1a1aa);
  }}
  .insp-cell p {{
    margin: 0;
    font-size: 12px;
    line-height: 1.45;
    color: var(--foreground, #f4f4f5);
  }}
  @media (max-width: 560px) {{
    .metrics {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    .insp-grid {{ grid-template-columns: 1fr; }}
  }}
</style>
</head>
<body>
<div class="wrap">
  <div class="box">
    <div class="bar-top">
      <div class="controls">
        <button id="btnPrev" title="Previous step (&larr;)">&larr; Prev</button>
        <button id="btnPlay" class="play-btn">Play</button>
        <button id="btnNext" title="Next step (&rarr;)">Next &rarr;</button>
        <span id="stepBadge" class="step-badge"></span>
      </div>
      <div class="round-pills" id="roundPills"></div>
    </div>

    <div class="scrubber-row">
      <input id="scrubber" type="range" min="1" max="1" value="1" />
      <div class="ticks" id="ticks"></div>
    </div>

    <div class="metrics">
      <div class="metric"><div class="metric-label">Discharged</div><div class="metric-val" id="mDischarged">0 / 0</div></div>
      <div class="metric"><div class="metric-label">Hard Walls</div><div class="metric-val" id="mWalls">0</div></div>
      <div class="metric"><div class="metric-label">LFL Dead Ends</div><div class="metric-val" id="mLfl">0</div></div>
      <div class="metric"><div class="metric-label">Portals</div><div class="metric-val" id="mPortals">0</div></div>
      <div class="metric"><div class="metric-label">Goal Rev</div><div class="metric-val" id="mRev">rev 1</div></div>
    </div>
  </div>

  <div class="box">
    <div class="tree-head">
      <div class="tree-title">
        <span id="treeTitle">{goal_title_esc}</span>
        <code class="goal-code">{goal_id_esc}</code>
      </div>
      <div class="controls" id="filterPills">
        <button data-filter="all" class="active-pill">All Paths</button>
        <button data-filter="verified">Verified &amp; Portals</button>
        <button data-filter="killed">Dead Ends &amp; Walls</button>
      </div>
    </div>

    <div class="svg-frame">
      <svg id="tree" viewBox="0 0 712 {svg_h}" xmlns="http://www.w3.org/2000/svg"></svg>
    </div>

    <div class="legend" style="margin-top: 9px;">
      <span class="leg-item"><span class="leg-swatch" style="background:var(--success, #22c55e)"></span>Discharged / PML</span>
      <span class="leg-item"><span class="leg-swatch" style="background:var(--destructive, #ef4444)"></span>LFL Dead End</span>
      <span class="leg-item"><span class="leg-swatch" style="background:var(--warning, #f59e0b)"></span>Hard NML Wall</span>
      <span class="leg-item"><span class="leg-swatch" style="background:var(--chart-4, var(--info, #a855f7))"></span>Portal</span>
      <span class="leg-item"><span class="leg-swatch" style="background:var(--chart-2, var(--primary, #14b8a6))"></span>Cross-Model Audit</span>
      <span class="leg-item"><span class="leg-swatch" style="background:var(--info, #3b82f6)"></span>Open Gate</span>
    </div>
  </div>

  <div class="box" id="inspector">
    <div class="inspector-top">
      <div class="insp-title" id="inspTitle"></div>
      <div class="insp-tags" id="inspTags"></div>
    </div>
    <div class="why-banner">
      <div class="why-head">
        <h4>Why This Hypothesis Was Chosen</h4>
        <div class="why-badges" id="inspWhyBadges"></div>
      </div>
      <p id="inspWhy"></p>
    </div>
    <div class="insp-grid">
      <div class="insp-cell">
        <h4>Hypothesis / Action</h4>
        <p id="inspAction"></p>
      </div>
      <div class="insp-cell">
        <h4>Deterministic Test / Kill-Test</h4>
        <p id="inspEvidence"></p>
      </div>
      <div class="insp-cell">
        <h4>Ratchet Impact</h4>
        <p id="inspImpact"></p>
      </div>
    </div>
  </div>
</div>

<script>
const DATA = {payload_json};
const NODES = DATA.nodes;
const EDGES = DATA.edges;
const STEPS = DATA.steps;
const JUMPS = DATA.jumps;
const SVG_H = DATA.svg_height;
const TOTAL_OBLS = DATA.total_obligations;

const COL_X = [12, 186, 366, 546];
const COL_W = [148, 152, 152, 154];
const COL_LABELS = ["1 · GOAL & WALLS", "2 · HYPOTHESES / DAG", "3 · TESTS & LFL", "4 · VERDICTS & AUDIT"];

const KIND_STYLE = {{
  discharged: {{ stroke: "var(--success, #22c55e)", fill: "var(--card, #18181b)", badge: "✓", pillClass: "st-discharged", label: "Discharged" }},
  lfl:        {{ stroke: "var(--destructive, #ef4444)", fill: "var(--destructive-surface, var(--card, #18181b))", badge: "✕", pillClass: "st-lfl", label: "LFL Dead End" }},
  wall:       {{ stroke: "var(--warning, #f59e0b)", fill: "var(--warning-surface, var(--card, #18181b))", badge: "⛔", pillClass: "st-wall", label: "Hard NML Wall" }},
  portal:     {{ stroke: "var(--chart-4, var(--info, #a855f7))", fill: "var(--card, #18181b)", badge: "⬡", pillClass: "st-portal", label: "Portal" }},
  audit:      {{ stroke: "var(--chart-2, var(--primary, #14b8a6))", fill: "var(--accent-surface, var(--card, #18181b))", badge: "★", pillClass: "st-audit", label: "Cross-Model Critic" }},
  open:       {{ stroke: "var(--info, #3b82f6)", fill: "var(--card, #18181b)", badge: "◎", pillClass: "st-open", label: "Open / Checkpoint" }}
}};

let currentStep = STEPS.length;
let selectedId = STEPS[STEPS.length - 1]?.focus || NODES[0]?.id;
let activeFilter = "all";
let playTimer = null;

const svg = document.getElementById("tree");
const scrubber = document.getElementById("scrubber");
const ticksEl = document.getElementById("ticks");
const roundPillsEl = document.getElementById("roundPills");
const nodeById = Object.fromEntries(NODES.map(n => [n.id, n]));

scrubber.max = String(Math.max(1, STEPS.length));
scrubber.value = String(currentStep);

JUMPS.forEach(j => {{
  const btn = document.createElement("button");
  btn.dataset.jump = String(j.step);
  btn.textContent = j.label;
  btn.addEventListener("click", () => {{ stopPlay(); setStep(j.step); }});
  roundPillsEl.appendChild(btn);
}});

function svgEl(tag, attrs = {{}}) {{
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
}}

function matchesFilter(node) {{
  if (activeFilter === "all") return true;
  if (activeFilter === "verified") return ["discharged", "portal", "audit", "open"].includes(node.kind);
  if (activeFilter === "killed") return ["lfl", "wall", "open"].includes(node.kind);
  return true;
}}

function renderTicks() {{
  ticksEl.innerHTML = "";
  STEPS.forEach(s => {{
    const dot = document.createElement("span");
    dot.className = "tick-dot" + (s.step === currentStep ? " is-current" : "");
    dot.style.background = s.step <= currentStep ? s.color : "var(--border, #3f3f46)";
    dot.style.opacity = s.step <= currentStep ? "1" : "0.4";
    const focusNode = nodeById[s.focus];
    dot.title = `Step ${{s.step}}: ${{focusNode ? focusNode.title : s.label}}`;
    dot.addEventListener("click", () => {{ stopPlay(); setStep(s.step); }});
    ticksEl.appendChild(dot);
  }});
}}

function renderInspector(node) {{
  if (!node) return;
  const st = KIND_STYLE[node.kind] || KIND_STYLE.open;
  document.getElementById("inspTitle").textContent = node.full_title || node.title;
  document.getElementById("inspWhy").textContent = node.why_chosen || "Selected to advance the active obligation DAG.";
  document.getElementById("inspAction").textContent = node.action || "";
  document.getElementById("inspEvidence").textContent = node.evidence || "";
  document.getElementById("inspImpact").textContent = node.impact || "";

  const tags = document.getElementById("inspTags");
  tags.innerHTML = "";
  [
    {{ text: `${{st.badge}} ${{st.label}}`, cls: `pill ${{st.pillClass}}` }},
    {{ text: `${{node.round}} · ${{node.actor}}`, cls: "pill" }},
    {{ text: node.refId, cls: "pill" }}
  ].forEach(t => {{
    const sp = document.createElement("span");
    sp.className = t.cls;
    sp.textContent = t.text;
    tags.appendChild(sp);
  }});

  const wb = document.getElementById("inspWhyBadges");
  wb.innerHTML = "";
  (node.why_badges || []).forEach(b => {{
    const sp = document.createElement("span");
    sp.className = "why-badge";
    sp.textContent = b;
    wb.appendChild(sp);
  }});
}}

function renderTree() {{
  svg.innerHTML = "";

  for (let c = 0; c < 4; c++) {{
    const x = COL_X[c];
    if (c > 0) {{
      svg.appendChild(svgEl("line", {{
        x1: x - 13, y1: 24, x2: x - 13, y2: SVG_H - 10,
        stroke: "var(--border, #27272a)", "stroke-width": "1", "stroke-dasharray": "3 4", opacity: "0.7"
      }}));
    }}
    const lbl = svgEl("text", {{ x: x + 2, y: 18, class: "col-hdr" }});
    lbl.textContent = COL_LABELS[c];
    svg.appendChild(lbl);
  }}

  const edgesG = svgEl("g");
  EDGES.forEach(e => {{
    const a = nodeById[e.from];
    const b = nodeById[e.to];
    if (!a || !b) return;
    const visible = e.step <= currentStep;
    const filterOk = matchesFilter(a) && matchesFilter(b);

    let d;
    if (a.col === b.col) {{
      const upper = a.y <= b.y ? a : b;
      const lower = a.y <= b.y ? b : a;
      const gap = lower.y - (upper.y + upper.h);
      if (gap <= 70) {{
        const cx = COL_X[upper.col] + COL_W[upper.col] / 2;
        d = `M ${{cx}} ${{upper.y + upper.h}} L ${{cx}} ${{lower.y}}`;
      }} else {{
        const lx = COL_X[upper.col];
        const y1 = upper.y + upper.h / 2;
        const y2 = lower.y + lower.h / 2;
        d = `M ${{lx}} ${{y1}} C ${{lx - 14}} ${{y1}}, ${{lx - 14}} ${{y2}}, ${{lx}} ${{y2}}`;
      }}
    }} else {{
      const left = a.col < b.col ? a : b;
      const right = a.col < b.col ? b : a;
      const x1 = COL_X[left.col] + COL_W[left.col];
      const y1 = left.y + left.h / 2;
      const x2 = COL_X[right.col];
      const y2 = right.y + right.h / 2;
      const dx = Math.max(24, (x2 - x1) * 0.52);
      d = `M ${{x1}} ${{y1}} C ${{x1 + dx}} ${{y1}}, ${{x2 - dx}} ${{y2}}, ${{x2}} ${{y2}}`;
    }}

    let stroke = "var(--muted-foreground, #a1a1aa)";
    let dash = "";
    if (e.style === "ok") stroke = "var(--success, #22c55e)";
    else if (e.style === "lfl") {{ stroke = "var(--destructive, #ef4444)"; dash = "4 3"; }}
    else if (e.style === "wall") {{ stroke = "var(--warning, #f59e0b)"; dash = "3 3"; }}
    else if (e.style === "portal") {{ stroke = "var(--chart-4, var(--info, #a855f7))"; dash = "2 2"; }}
    else if (e.style === "audit") stroke = "var(--chart-2, var(--primary, #14b8a6))";
    else if (e.style === "open") {{ stroke = "var(--info, #3b82f6)"; dash = "5 3"; }}

    const isHighlighted = (e.from === selectedId || e.to === selectedId) && visible;
    const op = !visible ? 0.1 : (!filterOk ? 0.12 : (isHighlighted ? 0.95 : 0.52));
    const attrs = {{
      d, fill: "none", stroke,
      "stroke-width": isHighlighted ? "2.2" : "1.35",
      opacity: String(op)
    }};
    if (dash) attrs["stroke-dasharray"] = dash;
    edgesG.appendChild(svgEl("path", attrs));
  }});
  svg.appendChild(edgesG);

  const nodesG = svgEl("g");
  NODES.forEach(n => {{
    const st = KIND_STYLE[n.kind] || KIND_STYLE.open;
    const visible = n.step <= currentStep;
    const filterOk = matchesFilter(n);
    const isSel = n.id === selectedId;
    const x = COL_X[n.col];
    const w = COL_W[n.col];

    const g = svgEl("g", {{
      class: "node-g",
      opacity: !visible ? "0.14" : (!filterOk ? "0.18" : "1")
    }});

    const tip = svgEl("title");
    tip.textContent = `Why chosen: ${{n.why_chosen || n.action}}`;
    g.appendChild(tip);

    if (isSel && visible) {{
      g.appendChild(svgEl("rect", {{
        x: x - 3, y: n.y - 3, width: w + 6, height: n.h + 6, rx: 9,
        fill: "none", stroke: "var(--ring, #3b82f6)", "stroke-width": "2"
      }}));
    }}

    g.appendChild(svgEl("rect", {{
      class: "node-rect",
      x, y: n.y, width: w, height: n.h, rx: 6,
      fill: st.fill, stroke: st.stroke,
      "stroke-width": isSel ? "1.8" : "1.15",
      "stroke-dasharray": !visible ? "3 3" : ""
    }}));

    g.appendChild(svgEl("rect", {{
      x: x + 1, y: n.y + 1, width: 3.5, height: n.h - 2, rx: 2,
      fill: st.stroke
    }}));

    const midY = n.y + Math.round(n.h / 2);
    const t1 = svgEl("text", {{ x: x + 10, y: midY - 3, class: "node-title" }});
    t1.textContent = `${{st.badge}} ${{n.title}}`;
    g.appendChild(t1);

    const t2 = svgEl("text", {{ x: x + 10, y: midY + 12, class: "node-sub" }});
    t2.textContent = n.sub;
    g.appendChild(t2);

    g.addEventListener("click", () => {{
      selectedId = n.id;
      if (n.step > currentStep) {{
        stopPlay();
        currentStep = n.step;
        scrubber.value = String(currentStep);
        updateMetrics();
      }}
      renderTicks();
      renderTree();
      renderInspector(n);
    }});

    nodesG.appendChild(g);
  }});
  svg.appendChild(nodesG);
}}

function updateMetrics() {{
  const s = STEPS[currentStep - 1] || {{ dis: 0, walls: 0, lfl: 0, portals: 0, rev: 1 }};
  document.getElementById("stepBadge").textContent = `Step ${{currentStep}} / ${{STEPS.length}}`;
  document.getElementById("mDischarged").textContent = `${{s.dis}} / ${{TOTAL_OBLS}}`;
  document.getElementById("mWalls").textContent = String(s.walls);
  document.getElementById("mLfl").textContent = String(s.lfl);
  document.getElementById("mPortals").textContent = String(s.portals);
  document.getElementById("mRev").textContent = `rev ${{s.rev}}`;

  document.querySelectorAll("#roundPills button").forEach(btn => {{
    btn.classList.toggle("active-pill", Number(btn.dataset.jump) === currentStep);
  }});
}}

function setStep(step) {{
  currentStep = Math.max(1, Math.min(STEPS.length, step));
  scrubber.value = String(currentStep);
  selectedId = STEPS[currentStep - 1]?.focus || NODES[0]?.id;
  updateMetrics();
  renderTicks();
  renderTree();
  renderInspector(nodeById[selectedId]);
}}

function stopPlay() {{
  if (playTimer) {{
    clearInterval(playTimer);
    playTimer = null;
    document.getElementById("btnPlay").textContent = "Play";
  }}
}}

scrubber.addEventListener("input", () => {{ stopPlay(); setStep(Number(scrubber.value)); }});
document.getElementById("btnPrev").addEventListener("click", () => {{ stopPlay(); setStep(currentStep - 1); }});
document.getElementById("btnNext").addEventListener("click", () => {{ stopPlay(); setStep(currentStep + 1); }});
document.getElementById("btnPlay").addEventListener("click", () => {{
  if (playTimer) {{ stopPlay(); return; }}
  if (currentStep >= STEPS.length) setStep(1);
  document.getElementById("btnPlay").textContent = "Pause";
  playTimer = setInterval(() => {{
    if (currentStep >= STEPS.length) {{ stopPlay(); return; }}
    setStep(currentStep + 1);
  }}, 950);
}});

document.addEventListener("keydown", (ev) => {{
  if (ev.key === "ArrowLeft") {{ stopPlay(); setStep(currentStep - 1); }}
  else if (ev.key === "ArrowRight") {{ stopPlay(); setStep(currentStep + 1); }}
}});

document.querySelectorAll("#filterPills button").forEach(btn => {{
  btn.addEventListener("click", () => {{
    activeFilter = btn.dataset.filter;
    document.querySelectorAll("#filterPills button").forEach(b => b.classList.toggle("active-pill", b === btn));
    renderTree();
  }});
}});

setStep(STEPS.length);
</script>
</body>
</html>
"""


def export_reasoning_tree(
    store: BrainStore,
    *,
    project_id: str | None = None,
    goal_id: str | None = None,
    output_path: str | Path | None = None,
    include_html: bool = False,
) -> dict[str, Any]:
    """Generate and persist an interactive HTML Reasoning Tree-Grid for a project/goal."""
    data = build_reasoning_tree_data(store, project_id=project_id, goal_id=goal_id)
    html = render_reasoning_tree_html(data)

    if output_path is not None:
        out = Path(output_path).expanduser().resolve()
    else:
        slug_p = re.sub(r"[^a-zA-Z0-9_-]+", "-", data["project_id"]).strip("-") or "project"
        out = (store.db_path.parent / "visuals" / f"{slug_p}_{data['goal_id']}_tree.html").resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")

    result: dict[str, Any] = {
        "project_id": data["project_id"],
        "goal_id": data["goal_id"],
        "goal_title": data["goal_title"],
        "goal_status": data["goal_status"],
        "html_path": str(out),
        "suggested_height": data["suggested_height"],
        "summary": data["summary"],
        "nodes": data["nodes"],
        "edges": data["edges"],
        "steps": data["steps"],
    }
    if include_html:
        result["html"] = html
    return result
