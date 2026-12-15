"""Portable Repo / PR Audit Export & Lossless Project Bundle Import (`braind export` / `braind import`)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from braind.db.schema import SCHEMA_VERSION
from braind.db.store import BrainStore, utcnow_iso
from braind.memory.store import MemoryStore


BUNDLE_FORMAT_VERSION = "lattice-bundle/1.0"
SUPPORTED_BUNDLE_FORMATS = (BUNDLE_FORMAT_VERSION, "lattice-brain-bundle/1.0")


def _compute_bundle_sha256(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def export_project_bundle(
    store: BrainStore,
    *,
    project_id: str,
    goal_id: str | None = None,
    actor: str = "operator",
    record_event: bool = True,
) -> dict[str, Any]:
    """Export a clean, portable, SHA-256-checksummed JSON bundle for a project (or single goal).

    Excludes soft-deleted/purged memories and local machine secrets.
    """
    with store.readonly() as conn:
        if goal_id:
            goals = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM goals WHERE project_id = ? AND goal_id = ? ORDER BY created_at ASC",
                    (project_id, goal_id),
                ).fetchall()
            ]
        else:
            goals = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM goals WHERE project_id = ? ORDER BY created_at ASC",
                    (project_id,),
                ).fetchall()
            ]

        goal_ids = [g["goal_id"] for g in goals]
        obligations: list[dict[str, Any]] = []
        obligation_edges: list[dict[str, Any]] = []
        branches: list[dict[str, Any]] = []
        witnesses: list[dict[str, Any]] = []

        if goal_ids:
            placeholders = ",".join("?" for _ in goal_ids)
            obligations = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM obligations WHERE goal_id IN ({placeholders}) ORDER BY created_at ASC",
                    goal_ids,
                ).fetchall()
            ]
            obl_ids = [o["obligation_id"] for o in obligations]
            if obl_ids:
                oph = ",".join("?" for _ in obl_ids)
                obligation_edges = [
                    dict(r)
                    for r in conn.execute(
                        f"SELECT from_id, to_id, edge_kind FROM obligation_edges WHERE from_id IN ({oph}) AND to_id IN ({oph})",
                        obl_ids + obl_ids,
                    ).fetchall()
                ]
            branches = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM branches WHERE goal_id IN ({placeholders}) ORDER BY created_at ASC",
                    goal_ids,
                ).fetchall()
            ]
            witnesses = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM witnesses WHERE goal_id IN ({placeholders}) ORDER BY created_at ASC",
                    goal_ids,
                ).fetchall()
            ]

        if goal_id:
            nml_walls = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM nml_walls WHERE project_id = ? AND (goal_id IS NULL OR goal_id = ?) ORDER BY created_at ASC",
                    (project_id, goal_id),
                ).fetchall()
            ]
        else:
            nml_walls = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM nml_walls WHERE project_id = ? ORDER BY created_at ASC",
                    (project_id,),
                ).fetchall()
            ]

        portals = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM portals WHERE project_id = ? ORDER BY created_at ASC",
                (project_id,),
            ).fetchall()
        ]
        portal_ids = [p["portal_id"] for p in portals]
        portal_supports: list[dict[str, Any]] = []
        if portal_ids:
            pph = ",".join("?" for _ in portal_ids)
            portal_supports = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM portal_supports WHERE portal_id IN ({pph}) ORDER BY created_at ASC",
                    portal_ids,
                ).fetchall()
            ]

        memory_items = [
            dict(r)
            for r in conn.execute(
                """
                SELECT memory_id, scope, user_id, project_id, thread_id, item_type,
                       title, content_text, content_sha256, source_ref, importance,
                       is_bookmark, preservation_level, state, created_at, updated_at
                FROM memory_items
                WHERE project_id = ? AND state = 'active'
                ORDER BY created_at ASC
                """,
                (project_id,),
            ).fetchall()
        ]

        kg_entities = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM kg_entities WHERE project_id = ? ORDER BY created_at ASC",
                (project_id,),
            ).fetchall()
        ]
        kg_edges = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM kg_edges WHERE project_id = ? ORDER BY recorded_at ASC",
                (project_id,),
            ).fetchall()
        ]

    data = {
        "goals": goals,
        "obligations": obligations,
        "obligation_edges": obligation_edges,
        "branches": branches,
        "nml_walls": nml_walls,
        "witnesses": witnesses,
        "portals": portals,
        "portal_supports": portal_supports,
        "memory_items": memory_items,
        "kg_entities": kg_entities,
        "kg_edges": kg_edges,
    }
    sha = _compute_bundle_sha256(data)
    bundle = {
        "format": BUNDLE_FORMAT_VERSION,
        "schema_version": SCHEMA_VERSION,
        "exported_at": utcnow_iso(),
        "project_id": project_id,
        "goal_id": goal_id,
        "bundle_sha256": sha,
        "counts": {k: len(v) for k, v in data.items()},
        "data": data,
    }

    if record_event:
        with store.transaction() as conn:
            store.append_event(
                conn,
                project_id=project_id,
                thread_id="portability",
                goal_id=goal_id,
                event_type="bundle_exported",
                actor=actor,
                payload={"bundle_sha256": sha, "counts": bundle["counts"]},
            )
    return bundle


def render_pr_audit_markdown(bundle: dict[str, Any]) -> str:
    """Render a crisp GitHub PR-ready Markdown Epistemic Audit Summary from an exported bundle."""
    data = bundle.get("data") or {}
    goals = data.get("goals") or []
    obligations = data.get("obligations") or []
    witnesses = data.get("witnesses") or []
    walls = [w for w in (data.get("nml_walls") or []) if int(w.get("active", 1)) == 1]
    hard_walls = [w for w in walls if w.get("severity") == "hard"]
    branches = data.get("branches") or []
    lfl_branches = [b for b in branches if b.get("manifold") == "lfl"]
    portals = [p for p in (data.get("portals") or []) if p.get("portal_status") in ("provisional", "confirmed", "strong")]

    discharged = [o for o in obligations if o.get("status") == "discharged"]
    open_obls = [o for o in obligations if o.get("status") not in ("discharged", "superseded", "waived")]

    server_exec_count = 0
    for w in witnesses:
        try:
            pl = json.loads(w.get("payload_json") or "{}")
        except (ValueError, TypeError):
            pl = {}
        if isinstance(pl, dict) and pl.get("provenance") == "server_executed":
            server_exec_count += 1

    lines: list[str] = [
        f"## LATTICE Epistemic PR Audit — `{bundle.get('project_id', 'unknown')}`",
        "",
        f"- **Exported:** `{bundle.get('exported_at', '')}` | **Bundle SHA-256:** `{str(bundle.get('bundle_sha256', ''))[:16]}`",
        f"- **Obligations:** `{len(discharged)}/{len(obligations)}` discharged (`{len(open_obls)}` open)",
        f"- **Witnesses:** `{len(witnesses)}` total (`{server_exec_count}` unforgeable `server_executed`)",
        f"- **Hard NML Walls Honored:** `{len(hard_walls)}` | **LFL Dead Ends Avoided:** `{len(lfl_branches)}` | **Active Portals:** `{len(portals)}`",
        "",
    ]

    if goals:
        lines.append("### Goals & Closure Posture")
        for g in goals:
            outcome = g.get("terminal_outcome") or "in_progress"
            lines.append(
                f"- **`{g['goal_id']}`** — {g['title']} (`status={g['status']}`, `outcome={outcome}`, `constraint={g['binding_constraint']}`)"
            )
        lines.append("")

    if obligations:
        lines.append("### Obligation Verification Ledger")
        lines.append("| Obligation | Status | Proof | Confidence | Basis |")
        lines.append("|---|---|---|---|---|")
        for o in obligations:
            basis = o.get("confidence_basis") or "—"
            lines.append(
                f"| `{o['obligation_id']}` {o['title']} | `{o['status']}` | `{o['proof_status']}` | `{float(o.get('confidence', 0.0)):.2f}` | `{basis}` |"
            )
        lines.append("")

    if witnesses:
        lines.append("### Deterministic & Empirical Witnesses")
        for w in witnesses:
            try:
                pl = json.loads(w.get("payload_json") or "{}")
            except (ValueError, TypeError):
                pl = {}
            provenance = str(pl["provenance"]) if isinstance(pl, dict) and pl.get("provenance") else "agent_reported"
            fp_tag = " · fingerprinted" if w.get("code_fingerprint_json") else ""
            lines.append(
                f"- `{w['witness_id']}` (`{w['witness_kind']}` / `{w['verdict']}` / `{w['confidence_basis']}` / **{provenance}**{fp_tag}) -> `{w.get('obligation_id')}` (conf `{float(w.get('confidence', 0.0)):.2f}`)"
            )
        lines.append("")

    if hard_walls:
        lines.append("### Hard NML Exclusion Walls Honored")
        for w in hard_walls:
            lines.append(f"- `{w['wall_id']}`: {w['statement']}")
        lines.append("")

    if lfl_branches:
        lines.append("### LFL Dead Ends Avoided (Negative-Space Memory)")
        for b in lfl_branches[:15]:
            lines.append(f"- `{b['branch_id']}` ({b['operator']}): {b['hypothesis']} — *{b.get('dead_end_reason') or 'pruned'}*")
        lines.append("")

    if portals:
        lines.append("### Validated Cross-Domain Portals")
        for p in portals:
            lines.append(
                f"- `{p['portal_id']}` (`{p['relation_kind']}`, `status={p['portal_status']}`, `n_ind={p['n_independent']}`, `H={float(p.get('hardness', 0.0)):.2f}`)"
            )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def import_project_bundle(
    store: BrainStore,
    memory_store: MemoryStore,
    bundle: dict[str, Any],
    *,
    target_project_id: str | None = None,
    verify_checksum: bool = True,
    actor: str = "operator",
) -> dict[str, Any]:
    """Idempotently import a portable LATTICE JSON bundle without overwriting existing rows."""
    if bundle.get("format") not in SUPPORTED_BUNDLE_FORMATS:
        raise ValueError(f"Unsupported bundle format: {bundle.get('format')!r}")
    data = bundle.get("data")
    if not isinstance(data, dict):
        raise ValueError("Bundle missing `data` object")

    expected_sha = bundle.get("bundle_sha256")
    actual_sha = _compute_bundle_sha256(data)
    if verify_checksum and expected_sha and expected_sha != actual_sha:
        raise ValueError(f"Bundle checksum mismatch: expected {expected_sha}, got {actual_sha}")

    dest_project = target_project_id or str(bundle.get("project_id") or "imported")
    inserted: dict[str, int] = {k: 0 for k in data.keys()}
    skipped: dict[str, int] = {k: 0 for k in data.keys()}

    with store.transaction() as conn:
        for g in data.get("goals") or []:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO goals(
                    goal_id, project_id, thread_id, title, goal_text,
                    binding_constraint, minimal_floor, cheapest_kill_test,
                    publish_threshold, status, terminal_outcome, closure_json,
                    revision, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    g["goal_id"], dest_project, g["thread_id"], g["title"], g["goal_text"],
                    g["binding_constraint"], g["minimal_floor"], g["cheapest_kill_test"],
                    g["publish_threshold"], g["status"], g.get("terminal_outcome"), g.get("closure_json"),
                    g.get("revision", 1), g["created_at"], g["updated_at"],
                ),
            )
            (inserted if cur.rowcount else skipped)["goals"] += 1

        for o in data.get("obligations") or []:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO obligations(
                    obligation_id, goal_id, kind, title, satisfaction_spec_json,
                    falsification_condition, criticality, status, proof_status,
                    confidence, confidence_basis, rationale, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    o["obligation_id"], o["goal_id"], o["kind"], o["title"], o["satisfaction_spec_json"],
                    o["falsification_condition"], o["criticality"], o["status"], o["proof_status"],
                    o["confidence"], o.get("confidence_basis"), o.get("rationale", ""),
                    o["created_at"], o["updated_at"],
                ),
            )
            (inserted if cur.rowcount else skipped)["obligations"] += 1

        for e in data.get("obligation_edges") or []:
            cur = conn.execute(
                "INSERT OR IGNORE INTO obligation_edges(from_id, to_id, edge_kind) VALUES (?, ?, ?)",
                (e["from_id"], e["to_id"], e["edge_kind"]),
            )
            (inserted if cur.rowcount else skipped)["obligation_edges"] += 1

        for b in data.get("branches") or []:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO branches(
                    branch_id, goal_id, obligation_id, parent_branch_id,
                    manifold, operator, hypothesis, structural_signature,
                    depth, child_fork_count, score_components_json, score_sb,
                    proof_status, dominated_by, dead_end_reason, rationale,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    b["branch_id"], b["goal_id"], b.get("obligation_id"), b.get("parent_branch_id"),
                    b["manifold"], b["operator"], b["hypothesis"], b["structural_signature"],
                    b["depth"], b["child_fork_count"], b["score_components_json"], b["score_sb"],
                    b["proof_status"], b.get("dominated_by"), b.get("dead_end_reason"), b.get("rationale", ""),
                    b["created_at"], b["updated_at"],
                ),
            )
            (inserted if cur.rowcount else skipped)["branches"] += 1

        for w in data.get("nml_walls") or []:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO nml_walls(
                    wall_id, goal_id, project_id, severity, statement,
                    match_tokens_json, provenance, active, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    w["wall_id"], w.get("goal_id"), dest_project, w["severity"], w["statement"],
                    w["match_tokens_json"], w["provenance"], w["active"], w["created_at"],
                ),
            )
            (inserted if cur.rowcount else skipped)["nml_walls"] += 1

        for wit in data.get("witnesses") or []:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO witnesses(
                    witness_id, goal_id, obligation_id, branch_id,
                    witness_kind, verdict, confidence, confidence_basis,
                    independence_group, source_artifact_id, payload_json,
                    payload_sha256, code_fingerprint_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    wit["witness_id"], wit["goal_id"], wit.get("obligation_id"), wit.get("branch_id"),
                    wit["witness_kind"], wit["verdict"], wit["confidence"], wit["confidence_basis"],
                    wit["independence_group"], wit["source_artifact_id"], wit["payload_json"],
                    wit["payload_sha256"], wit.get("code_fingerprint_json"), wit["created_at"],
                ),
            )
            (inserted if cur.rowcount else skipped)["witnesses"] += 1

        for p in data.get("portals") or []:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO portals(
                    portal_id, project_id, goal_id, endpoint_a_json, endpoint_a_hash,
                    endpoint_b_json, endpoint_b_hash, middle_json, relation_kind,
                    direction, covered_element_ids_json, covered_relation_ids_json,
                    unmatched_source_ids_json, unmatched_target_ids_json,
                    coherence_tests_json, parity_ok, incidence_ok, delta, i_re,
                    n_independent, hardness, portal_status, stale_reason,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    p["portal_id"], dest_project, p.get("goal_id"), p["endpoint_a_json"], p["endpoint_a_hash"],
                    p["endpoint_b_json"], p["endpoint_b_hash"], p["middle_json"], p["relation_kind"],
                    p["direction"], p["covered_element_ids_json"], p["covered_relation_ids_json"],
                    p["unmatched_source_ids_json"], p["unmatched_target_ids_json"],
                    p["coherence_tests_json"], p["parity_ok"], p["incidence_ok"], p["delta"], p["i_re"],
                    p["n_independent"], p["hardness"], p["portal_status"], p.get("stale_reason"),
                    p["created_at"], p["updated_at"],
                ),
            )
            (inserted if cur.rowcount else skipped)["portals"] += 1

        for ps in data.get("portal_supports") or []:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO portal_supports(
                    support_id, portal_id, independence_group, source_artifact_id, summary, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    ps["support_id"], ps["portal_id"], ps["independence_group"],
                    ps["source_artifact_id"], ps["summary"], ps["created_at"],
                ),
            )
            (inserted if cur.rowcount else skipped)["portal_supports"] += 1

        imported_mem_ids: list[str] = []
        for m in data.get("memory_items") or []:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO memory_items(
                    memory_id, scope, user_id, project_id, thread_id, item_type,
                    title, content_text, content_sha256, source_ref, importance,
                    is_bookmark, preservation_level, state, access_count, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', 0, ?, ?)
                """,
                (
                    m["memory_id"], m["scope"], m.get("user_id"),
                    dest_project if m["scope"] in ("project", "thread") else m.get("project_id"),
                    m.get("thread_id"), m["item_type"], m["title"], m["content_text"],
                    m["content_sha256"], m["source_ref"], m["importance"],
                    m["is_bookmark"], m.get("preservation_level"), m["created_at"], m["updated_at"],
                ),
            )
            if cur.rowcount:
                inserted["memory_items"] += 1
                imported_mem_ids.append(m["memory_id"])
                conn.execute(
                    "INSERT INTO memory_fts(memory_id, title, content_text) VALUES (?, ?, ?)",
                    (m["memory_id"], m["title"], m["content_text"]),
                )
            else:
                skipped["memory_items"] += 1

        for ke in data.get("kg_entities") or []:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO kg_entities(
                    entity_id, project_id, canonical_name, entity_type, aliases_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ke["entity_id"], dest_project, ke["canonical_name"], ke["entity_type"],
                    ke["aliases_json"], ke["created_at"], ke.get("updated_at") or ke["created_at"],
                ),
            )
            (inserted if cur.rowcount else skipped)["kg_entities"] += 1

        for kedge in data.get("kg_edges") or []:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO kg_edges(
                    edge_id, project_id, from_entity_id, to_entity_id, predicate,
                    is_functional, truth_status, confidence, valid_time_start,
                    valid_time_end, recorded_at, superseded_by_edge_id,
                    source_memory_id, source_excerpt, source_text_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    kedge["edge_id"], dest_project, kedge["from_entity_id"], kedge["to_entity_id"],
                    kedge["predicate"], kedge.get("is_functional", 0), kedge["truth_status"],
                    kedge["confidence"], kedge["valid_time_start"], kedge.get("valid_time_end"),
                    kedge["recorded_at"], kedge.get("superseded_by_edge_id"),
                    kedge.get("source_memory_id"), kedge["source_excerpt"], kedge["source_text_hash"],
                ),
            )
            (inserted if cur.rowcount else skipped)["kg_edges"] += 1

        store.append_event(
            conn,
            project_id=dest_project,
            thread_id="portability",
            event_type="bundle_imported",
            actor=actor,
            payload={"bundle_sha256": actual_sha, "inserted": inserted, "skipped": skipped},
        )

    if imported_mem_ids:
        memory_store.reindex_embeddings(project_id=dest_project)

    return {
        "project_id": dest_project,
        "bundle_sha256": actual_sha,
        "inserted": inserted,
        "skipped": skipped,
    }
