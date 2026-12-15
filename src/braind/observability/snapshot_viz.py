"""Live Current Frontier HUD & Memory Snapshot visualizer for LATTICE-BRAIN.

Renders a focused cockpit combining:
1. Current Frontier (active open obligations, competing PML hypotheses with S_b
   score bars & selection rationales, live MCL-Lite steering guidance, next
   intervention kill-test, guarding Hard NML walls, recent LFL dead ends, portals).
2. Current Memory Snapshot (Working Set files, Scoped Memories & Bookmarks,
   Bi-Temporal KG facts with verbatim source excerpts, Pending Dream Proposals,
   and soft-deleted tombstone counts — with scope filters and instant search).

Works both when a goal is active/paused/closed AND for memory-only projects
with zero goals compiled yet.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from braind.db.store import BrainStore
from braind.memory.working_set import WorkingSetManager
from braind.observability.tree_viz import (
    _OPERATOR_MEANINGS,
    _format_score_drivers,
    _resolve_goal,
    _truncate,
)


def _load_memory_snapshot(
    store: BrainStore,
    working_set: WorkingSetManager | None,
    *,
    project_id: str | None,
    thread_id: str | None = None,
) -> dict[str, Any]:
    with store.readonly() as conn:
        if project_id:
            mem_rows = conn.execute(
                """
                SELECT memory_id, scope, user_id, project_id, thread_id, item_type,
                       title, content_text, source_ref, importance, is_bookmark,
                       preservation_level, state, access_count, created_at, updated_at
                FROM memory_items
                WHERE state = 'active'
                  AND (scope = 'global' OR project_id = ?)
                ORDER BY is_bookmark DESC, importance DESC, updated_at DESC
                LIMIT 60
                """,
                (project_id,),
            ).fetchall()
            deleted_count = conn.execute(
                """
                SELECT COUNT(*) AS c FROM memory_items
                WHERE state = 'soft_deleted' AND (scope = 'global' OR project_id = ?)
                """,
                (project_id,),
            ).fetchone()["c"]
            kg_rows = conn.execute(
                """
                SELECT e.edge_id, e1.canonical_name AS from_entity, e1.entity_type AS from_type,
                       e.predicate, e2.canonical_name AS to_entity, e2.entity_type AS to_type,
                       e.truth_status, e.confidence, e.valid_time_start, e.valid_time_end,
                       e.source_excerpt, e.recorded_at
                FROM kg_edges e
                JOIN kg_entities e1 ON e1.entity_id = e.from_entity_id
                JOIN kg_entities e2 ON e2.entity_id = e.to_entity_id
                WHERE e.project_id = ?
                ORDER BY CASE e.truth_status WHEN 'active' THEN 0 ELSE 1 END, e.recorded_at DESC
                LIMIT 50
                """,
                (project_id,),
            ).fetchall()
            dream_rows = conn.execute(
                """
                SELECT proposal_id, project_id, kind, status, title, payload_json,
                       evidence_refs_json, created_at
                FROM dream_proposals
                WHERE project_id = ?
                ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, created_at DESC
                LIMIT 30
                """,
                (project_id,),
            ).fetchall()
        else:
            mem_rows = conn.execute(
                """
                SELECT memory_id, scope, user_id, project_id, thread_id, item_type,
                       title, content_text, source_ref, importance, is_bookmark,
                       preservation_level, state, access_count, created_at, updated_at
                FROM memory_items
                WHERE state = 'active'
                ORDER BY is_bookmark DESC, importance DESC, updated_at DESC
                LIMIT 60
                """
            ).fetchall()
            deleted_count = conn.execute(
                "SELECT COUNT(*) AS c FROM memory_items WHERE state = 'soft_deleted'"
            ).fetchone()["c"]
            kg_rows = conn.execute(
                """
                SELECT e.edge_id, e1.canonical_name AS from_entity, e1.entity_type AS from_type,
                       e.predicate, e2.canonical_name AS to_entity, e2.entity_type AS to_type,
                       e.truth_status, e.confidence, e.valid_time_start, e.valid_time_end,
                       e.source_excerpt, e.recorded_at
                FROM kg_edges e
                JOIN kg_entities e1 ON e1.entity_id = e.from_entity_id
                JOIN kg_entities e2 ON e2.entity_id = e.to_entity_id
                ORDER BY CASE e.truth_status WHEN 'active' THEN 0 ELSE 1 END, e.recorded_at DESC
                LIMIT 50
                """
            ).fetchall()
            dream_rows = conn.execute(
                """
                SELECT proposal_id, project_id, kind, status, title, payload_json,
                       evidence_refs_json, created_at
                FROM dream_proposals
                ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, created_at DESC
                LIMIT 30
                """
            ).fetchall()

    memories = [dict(r) for r in mem_rows]
    kg_edges = [dict(r) for r in kg_rows]
    dreams = []
    for r in dream_rows:
        d = dict(r)
        try:
            d["evidence_refs"] = json.loads(d.pop("evidence_refs_json", "[]"))
        except (ValueError, TypeError):
            d["evidence_refs"] = []
        try:
            d["payload"] = json.loads(d.pop("payload_json", "{}"))
        except (ValueError, TypeError):
            d["payload"] = {}
        dreams.append(d)

    ws_files: list[dict[str, Any]] = []
    if working_set is not None:
        if project_id:
            for fname, body in sorted(working_set.read_scope_bundle("project", project_id).items()):
                if body.strip():
                    ws_files.append({"scope": "project", "scope_id": project_id, "filename": fname, "content": body.replace("\\n", "\n").strip()})
        if thread_id:
            for fname, body in sorted(working_set.read_scope_bundle("thread", thread_id).items()):
                if body.strip():
                    ws_files.append({"scope": "thread", "scope_id": thread_id, "filename": fname, "content": body.replace("\\n", "\n").strip()})
        for fname, body in sorted(working_set.read_scope_bundle("global").items()):
            if body.strip():
                ws_files.append({"scope": "global", "scope_id": "global", "filename": fname, "content": body.replace("\\n", "\n").strip()})

    by_scope: dict[str, int] = {}
    for m in memories:
        by_scope[m["scope"]] = by_scope.get(m["scope"], 0) + 1

    return {
        "counts": {
            "active_memories": len(memories),
            "bookmarks": sum(1 for m in memories if m["is_bookmark"]),
            "working_set_files": len(ws_files),
            "kg_active": sum(1 for e in kg_edges if e["truth_status"] == "active"),
            "kg_total": len(kg_edges),
            "dreams_pending": sum(1 for d in dreams if d["status"] == "pending"),
            "dreams_total": len(dreams),
            "soft_deleted": int(deleted_count),
            "by_scope": by_scope,
        },
        "working_set": ws_files,
        "memories": memories,
        "kg_edges": kg_edges,
        "dreams": dreams,
    }


def _load_recent_activity(
    store: BrainStore,
    *,
    project_id: str | None,
    goal_id: str | None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Build a plain-English, deduplicated recent activity timeline from `run_events`."""
    with store.readonly() as conn:
        clauses: list[str] = []
        params: list[Any] = []
        if project_id and project_id != "global":
            clauses.append("project_id = ?")
            params.append(project_id)
        if goal_id:
            clauses.append("(goal_id = ? OR goal_id IS NULL)")
            params.append(goal_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"""
            SELECT seq, event_id, event_type, actor, payload_json, created_at
            FROM run_events
            {where}
            ORDER BY seq DESC
            LIMIT 40
            """,
            params,
        ).fetchall()

        obl_titles = {
            r["obligation_id"]: r["title"]
            for r in conn.execute(
                "SELECT obligation_id, title FROM obligations WHERE goal_id = ?" if goal_id else "SELECT obligation_id, title FROM obligations",
                (goal_id,) if goal_id else (),
            ).fetchall()
        }
        branch_hyps = {
            r["branch_id"]: r["hypothesis"]
            for r in conn.execute(
                "SELECT branch_id, hypothesis FROM branches WHERE goal_id = ?" if goal_id else "SELECT branch_id, hypothesis FROM branches",
                (goal_id,) if goal_id else (),
            ).fetchall()
        }
        kg_triples = {
            r["edge_id"]: f"{r['s']} {r['predicate']} {r['o']}"
            for r in conn.execute(
                """
                SELECT e.edge_id, e1.canonical_name AS s, e.predicate, e2.canonical_name AS o
                FROM kg_edges e
                JOIN kg_entities e1 ON e1.entity_id = e.from_entity_id
                JOIN kg_entities e2 ON e2.entity_id = e.to_entity_id
                """
            ).fetchall()
        }

    items: list[dict[str, Any]] = []
    seen_discharged_obls: set[str] = set()
    for r in rows:
        et = r["event_type"]
        try:
            pl = json.loads(r["payload_json"])
        except (ValueError, TypeError):
            pl = {}

        if et == "obligation_discharged":
            oid = str(pl.get("obligation_id") or "")
            seen_discharged_obls.add(oid)
            title = obl_titles.get(oid) or oid
            conf = pl.get("confidence")
            conf_str = f" (conf {float(conf):.2f})" if conf is not None else ""
            items.append(
                {
                    "seq": r["seq"],
                    "kind": "ok",
                    "tag": "discharged",
                    "actor": r["actor"],
                    "at": r["created_at"],
                    "text": f"Discharged: {_truncate(title, 110)}{conf_str}",
                }
            )
        elif et == "witness_submitted":
            oid = str(pl.get("obligation_id") or "")
            if oid in seen_discharged_obls:
                continue  # Avoid duplicate back-to-back row right after obligation_discharged
            title = obl_titles.get(oid) or oid
            items.append(
                {
                    "seq": r["seq"],
                    "kind": "info",
                    "tag": "witness",
                    "actor": r["actor"],
                    "at": r["created_at"],
                    "text": f"Submitted evidence for {_truncate(title, 100)} ({pl.get('proof_status', 'submitted')})",
                }
            )
        elif et == "nml_added":
            sev = str(pl.get("severity") or "hard").upper()
            stmt = _truncate(str(pl.get("statement") or ""), 115)
            items.append(
                {
                    "seq": r["seq"],
                    "kind": "warn",
                    "tag": f"{sev} NML",
                    "actor": r["actor"],
                    "at": r["created_at"],
                    "text": f"Locked wall: {stmt}",
                }
            )
        elif et in ("branch_demoted_lfl", "branch_rejected_nml", "branch_pruned_dominated"):
            bid = str(pl.get("branch_id") or "")
            hyp = branch_hyps.get(bid) or str(pl.get("reason") or bid)
            reason = str(pl.get("reason") or "").strip()
            msg = f"Killed dead end: {_truncate(hyp, 95)}"
            if reason and reason != hyp:
                msg += f" — {_truncate(reason, 65)}"
            items.append(
                {
                    "seq": r["seq"],
                    "kind": "err",
                    "tag": "LFL dead end",
                    "actor": r["actor"],
                    "at": r["created_at"],
                    "text": msg,
                }
            )
        elif et == "branch_created":
            bid = str(pl.get("branch_id") or "")
            hyp = branch_hyps.get(bid) or bid
            op = pl.get("operator", "")
            items.append(
                {
                    "seq": r["seq"],
                    "kind": "ok",
                    "tag": op or "PML branch",
                    "actor": r["actor"],
                    "at": r["created_at"],
                    "text": f"Added PML hypothesis: {_truncate(hyp, 110)}",
                }
            )
        elif et == "goal_compiled":
            if pl.get("action") == "obligation_refined":
                rev = pl.get("goal_revision", "")
                added = len(pl.get("added_obligations") or {})
                reason = _truncate(str(pl.get("reason") or ""), 85)
                items.append(
                    {
                        "seq": r["seq"],
                        "kind": "info",
                        "tag": f"refined rev {rev}",
                        "actor": r["actor"],
                        "at": r["created_at"],
                        "text": f"Refined DAG (+{added} sub-obligations)" + (f": {reason}" if reason else ""),
                    }
                )
            else:
                items.append(
                    {
                        "seq": r["seq"],
                        "kind": "info",
                        "tag": "compiled",
                        "actor": r["actor"],
                        "at": r["created_at"],
                        "text": f"Compiled goal: {_truncate(str(pl.get('title') or ''), 110)}",
                    }
                )
        elif et == "goal_closed":
            outcome = str(pl.get("outcome") or "closed")
            items.append(
                {
                    "seq": r["seq"],
                    "kind": "ok" if outcome == "verified_conclusion" else "info",
                    "tag": "closed" if outcome == "verified_conclusion" else "checkpoint",
                    "actor": r["actor"],
                    "at": r["created_at"],
                    "text": f"Publish Gate evaluated -> {outcome}",
                }
            )
        elif et == "portal_checked":
            items.append(
                {
                    "seq": r["seq"],
                    "kind": "portal",
                    "tag": "portal",
                    "actor": r["actor"],
                    "at": r["created_at"],
                    "text": f"Qualified cross-domain Portal ({pl.get('portal_status', 'checked')}, H={pl.get('hardness', '')})",
                }
            )
        elif et == "kg_fact_upserted":
            eid = str(pl.get("edge_id") or "")
            triple = kg_triples.get(eid) or str(pl.get("predicate") or eid)
            items.append(
                {
                    "seq": r["seq"],
                    "kind": "ok",
                    "tag": "KG fact",
                    "actor": r["actor"],
                    "at": r["created_at"],
                    "text": f"Verified fact: {_truncate(triple, 110)}",
                }
            )
        elif et == "dream_proposed":
            items.append(
                {
                    "seq": r["seq"],
                    "kind": "portal",
                    "tag": "dream",
                    "actor": r["actor"],
                    "at": r["created_at"],
                    "text": f"Dream proposal: {_truncate(str(pl.get('title') or ''), 110)}",
                }
            )
        elif et == "working_set_updated":
            fn = str(pl.get("filename") or "working-set")
            items.append(
                {
                    "seq": r["seq"],
                    "kind": "info",
                    "tag": "working set",
                    "actor": r["actor"],
                    "at": r["created_at"],
                    "text": f"Updated {pl.get('scope', 'project')}/{fn}",
                }
            )
        elif et == "memory_written":
            items.append(
                {
                    "seq": r["seq"],
                    "kind": "info",
                    "tag": "memory",
                    "actor": r["actor"],
                    "at": r["created_at"],
                    "text": f"Saved memory: {_truncate(str(pl.get('title') or pl.get('memory_id') or ''), 110)}",
                }
            )
        elif et in ("mcl_reflection", "mcl_decision_recorded"):
            act = str(pl.get("recommended_action") or pl.get("chosen_action") or "steered")
            items.append(
                {
                    "seq": r["seq"],
                    "kind": "info",
                    "tag": "MCL",
                    "actor": r["actor"],
                    "at": r["created_at"],
                    "text": f"MCL steering -> {act}",
                }
            )

        if len(items) >= limit:
            break

    return items


def build_current_snapshot_data(
    store: BrainStore,
    *,
    working_set: WorkingSetManager | None = None,
    mcl: Any | None = None,
    project_id: str | None = None,
    goal_id: str | None = None,
    require_goal: bool = True,
) -> dict[str, Any]:
    """Build structured Current Frontier + Memory Snapshot payload from live SQLite & Working Set."""
    goal: dict[str, Any] | None = None
    try:
        goal = _resolve_goal(store, project_id=project_id, goal_id=goal_id)
    except ValueError:
        if require_goal:
            raise
        goal = None

    pid = (goal["project_id"] if goal else None) or project_id or "global"
    tid = goal["thread_id"] if goal else None

    frontier: dict[str, Any] = {
        "has_goal": goal is not None,
        "goal": None,
        "progress": {"discharged": 0, "total": 0, "percent": 0},
        "open_obligations": [],
        "pml_branches": [],
        "hard_walls": [],
        "recent_lfl": [],
        "portals": [],
        "next_intervention": None,
        "mcl_steering": None,
    }

    if goal is not None:
        gid = goal["goal_id"]
        with store.readonly() as conn:
            obligations = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM obligations WHERE goal_id = ? ORDER BY created_at ASC, obligation_id ASC",
                    (gid,),
                ).fetchall()
            ]
            branches = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM branches WHERE goal_id = ? ORDER BY manifold ASC, score_sb DESC, created_at DESC",
                    (gid,),
                ).fetchall()
            ]
            walls = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT * FROM nml_walls
                    WHERE active = 1 AND project_id = ? AND (goal_id IS NULL OR goal_id = ?)
                    ORDER BY created_at DESC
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
                    ORDER BY updated_at DESC
                    """,
                    (gid, pid),
                ).fetchall()
            ]
            events = [
                {**dict(r), "payload": json.loads(r["payload_json"])}
                for r in conn.execute(
                    "SELECT * FROM run_events WHERE goal_id = ? ORDER BY seq ASC",
                    (gid,),
                ).fetchall()
            ]

        refine_reason: dict[str, str] = {}
        last_actor = "agent"
        for evt in events:
            if evt.get("actor"):
                last_actor = evt["actor"]
            if evt["event_type"] == "goal_compiled" and evt["payload"].get("action") == "obligation_refined":
                reason = str(evt["payload"].get("reason") or "").strip()
                if reason:
                    for oid in (evt["payload"].get("added_obligations") or {}).values():
                        refine_reason[oid] = reason

        discharged_n = sum(1 for o in obligations if o["status"] == "discharged")
        total_n = len(obligations)
        pct = int(round((discharged_n / total_n) * 100)) if total_n else 0

        open_obls = []
        recent_discharged = []
        for o in obligations:
            if o["status"] == "discharged":
                recent_discharged.append(
                    {
                        "obligation_id": o["obligation_id"],
                        "title": o["title"],
                        "proof_status": o["proof_status"],
                        "confidence": float(o["confidence"]),
                        "updated_at": o["updated_at"],
                    }
                )
                continue
            if o["status"] in ("superseded", "waived"):
                continue
            sat = {}
            try:
                sat = json.loads(o["satisfaction_spec_json"])
            except (ValueError, TypeError):
                sat = {}
            why = (
                str(o.get("rationale") or "").strip()
                or refine_reason.get(o["obligation_id"], "")
                or sat.get("description")
                or f"Open {o['criticality']}-criticality gate blocking Publish Gate (theta={goal['publish_threshold']:.2f})."
            )
            open_obls.append(
                {
                    "obligation_id": o["obligation_id"],
                    "title": o["title"],
                    "status": o["status"],
                    "proof_status": o["proof_status"],
                    "criticality": o["criticality"],
                    "confidence": float(o["confidence"]),
                    "falsification_condition": o["falsification_condition"],
                    "why_chosen": why,
                }
            )

        pml_list = []
        lfl_list = []
        for b in branches:
            op = b["operator"]
            score_summary, score_badges = _format_score_drivers(b["score_components_json"], float(b["score_sb"]))
            explicit_rat = str(b.get("rationale") or "").strip()
            op_desc = _OPERATOR_MEANINGS.get(op, f"Applied PLR operator {op}")
            why = f"{explicit_rat} ({score_summary})" if explicit_rat else f"{op_desc}. {score_summary}"
            entry = {
                "branch_id": b["branch_id"],
                "operator": op,
                "hypothesis": b["hypothesis"],
                "score_sb": float(b["score_sb"]),
                "proof_status": b["proof_status"],
                "dead_end_reason": b["dead_end_reason"],
                "why_chosen": why,
                "why_badges": [op, *score_badges],
            }
            if b["manifold"] == "pml":
                pml_list.append(entry)
            else:
                lfl_list.append(entry)

        portal_list = []
        for p in portals:
            ep_a = json.loads(p["endpoint_a_json"])
            ep_b = json.loads(p["endpoint_b_json"])
            portal_list.append(
                {
                    "portal_id": p["portal_id"],
                    "domain_a": ep_a.get("domain", "Domain A"),
                    "domain_b": ep_b.get("domain", "Domain B"),
                    "relation_kind": p["relation_kind"],
                    "status": p["portal_status"],
                    "n_independent": int(p["n_independent"]),
                    "hardness": float(p["hardness"]),
                    "i_re": float(p["i_re"]),
                }
            )

        closure_meta: dict[str, Any] = {}
        if goal.get("closure_json"):
            try:
                closure_meta = json.loads(goal["closure_json"])
            except (ValueError, TypeError):
                closure_meta = {}
        next_int = closure_meta.get("next_intervention") if isinstance(closure_meta, dict) else None

        mcl_steer = None
        if mcl is not None:
            try:
                raw_steer = mcl.reflect_and_steer(gid, record_event=False)
                mcl_steer = {
                    "recommended_action": raw_steer.get("recommended_action"),
                    "policy_source": raw_steer.get("policy_source"),
                    "preferred_operators": list(raw_steer.get("preferred_operators") or []),
                    "deprioritized_operators": list(raw_steer.get("deprioritized_operators") or []),
                    "guidance": raw_steer.get("next_hypothesis_guidance", ""),
                    "observed_patterns": list(raw_steer.get("observed_patterns") or [])[:4],
                }
            except ValueError:
                mcl_steer = None

        frontier = {
            "has_goal": True,
            "goal": {
                "goal_id": gid,
                "project_id": pid,
                "thread_id": tid,
                "title": goal["title"],
                "goal_text": goal["goal_text"],
                "status": goal["status"],
                "terminal_outcome": goal.get("terminal_outcome"),
                "revision": int(goal["revision"]),
                "binding_constraint": goal["binding_constraint"],
                "minimal_floor": goal["minimal_floor"],
                "cheapest_kill_test": goal["cheapest_kill_test"],
                "publish_threshold": float(goal["publish_threshold"]),
                "last_actor": last_actor,
                "updated_at": goal["updated_at"],
            },
            "progress": {"discharged": discharged_n, "total": total_n, "percent": pct},
            "open_obligations": open_obls,
            "recent_discharged": sorted(recent_discharged, key=lambda x: x["updated_at"], reverse=True)[:5],
            "pml_branches": pml_list[:6],
            "hard_walls": [
                {
                    "wall_id": w["wall_id"],
                    "severity": w["severity"],
                    "statement": w["statement"],
                    "provenance": w["provenance"],
                }
                for w in walls
                if w["severity"] == "hard"
            ],
            "recent_lfl": lfl_list[:6],
            "portals": portal_list,
            "next_intervention": next_int if isinstance(next_int, dict) else None,
            "mcl_steering": mcl_steer,
        }

    memory = _load_memory_snapshot(store, working_set, project_id=pid if pid != "global" else None, thread_id=tid)
    recent_activity = _load_recent_activity(
        store,
        project_id=pid if pid != "global" else None,
        goal_id=goal["goal_id"] if goal else None,
        limit=8,
    )

    return {
        "project_id": pid,
        "goal_id": goal["goal_id"] if goal else None,
        "goal_title": goal["title"] if goal else f"State Update ({pid})",
        "goal_status": goal["status"] if goal else "memory_only",
        "frontier": frontier,
        "memory": memory,
        "recent_activity": recent_activity,
        "summary": {
            "discharged": frontier["progress"]["discharged"],
            "total_obligations": frontier["progress"]["total"],
            "open_obligations": len(frontier["open_obligations"]),
            "pml_branches": len(frontier["pml_branches"]),
            "hard_walls": len(frontier["hard_walls"]),
            "lfl_dead_ends": len(frontier["recent_lfl"]),
            "portals": len(frontier["portals"]),
            **memory["counts"],
        },
    }


def render_current_snapshot_html(data: dict[str, Any], *, initial_tab: str = "frontier") -> str:
    """Render a self-contained T3-theme-compatible Live Frontier HUD + Memory Snapshot."""
    tab_default = "memory" if (initial_tab == "memory" or not data["frontier"]["has_goal"]) else "frontier"
    payload_json = json.dumps({**data, "initial_tab": tab_default}, ensure_ascii=False).replace("</", "<\\/")
    title_esc = (
        str(data["goal_title"])
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>LATTICE-BRAIN Live Cockpit — {title_esc}</title>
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
  .top-row {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 10px;
  }}
  .title-block {{
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }}
  .title-line {{
    font-size: 14px;
    font-weight: 600;
    line-height: 1.3;
  }}
  .meta-row {{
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
  .pill.ok {{ border-color: var(--success, #22c55e); color: var(--success, #22c55e); }}
  .pill.warn {{ border-color: var(--warning, #f59e0b); color: var(--warning, #f59e0b); background: var(--warning-surface, var(--secondary, #27272a)); }}
  .pill.err {{ border-color: var(--destructive, #ef4444); color: var(--destructive, #ef4444); background: var(--destructive-surface, var(--secondary, #27272a)); }}
  .pill.info {{ border-color: var(--info, #3b82f6); color: var(--info, #3b82f6); }}
  .pill.portal {{ border-color: var(--chart-4, var(--info, #a855f7)); color: var(--chart-4, var(--info, #a855f7)); }}
  .tabs {{
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }}
  button {{
    font-family: inherit;
    font-size: 12px;
    font-weight: 500;
    color: var(--foreground, #f4f4f5);
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    border-radius: calc(var(--radius, 10px) - 3px);
    padding: 5px 11px;
    cursor: pointer;
    transition: border-color 0.15s, background 0.15s;
  }}
  button:hover {{ border-color: var(--ring, #3b82f6); }}
  button.active-tab {{
    background: var(--accent-surface, var(--secondary, #27272a));
    border-color: var(--accent, var(--ring, #3b82f6));
    color: var(--foreground, #f4f4f5);
    font-weight: 600;
  }}
  .prog-wrap {{
    display: flex;
    align-items: center;
    gap: 10px;
  }}
  .prog-track {{
    flex: 1;
    height: 7px;
    border-radius: 999px;
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    overflow: hidden;
  }}
  .prog-fill {{
    height: 100%;
    background: var(--success, #22c55e);
    border-radius: 999px;
  }}
  .prog-lbl {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11px;
    color: var(--muted-foreground, #a1a1aa);
    white-space: nowrap;
  }}
  .hidden {{ display: none !important; }}
  .sec-hdr {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    margin-bottom: 10px;
  }}
  .sec-title {{
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--muted-foreground, #a1a1aa);
  }}
  .stack {{
    display: flex;
    flex-direction: column;
    gap: 10px;
  }}
  .guard-scroll {{
    max-height: 320px;
    overflow-y: auto;
    padding-right: 3px;
  }}
  .grid-2 {{
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px;
  }}
  .metrics {{
    display: grid;
    grid-template-columns: repeat(6, minmax(0, 1fr));
    gap: 8px;
    margin-bottom: 12px;
  }}
  .metric {{
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    border-radius: calc(var(--radius, 10px) - 3px);
    padding: 7px 9px;
  }}
  .metric-label {{
    font-size: 9.5px;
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
  .card {{
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    border-radius: calc(var(--radius, 10px) - 3px);
    padding: 11px 12px;
  }}
  .card.accent-info {{ border-left: 3px solid var(--info, #3b82f6); }}
  .card.accent-ok {{ border-left: 3px solid var(--success, #22c55e); }}
  .card.accent-warn {{ border-left: 3px solid var(--warning, #f59e0b); background: var(--warning-surface, var(--secondary, #27272a)); }}
  .card.accent-err {{ border-left: 3px solid var(--destructive, #ef4444); background: var(--destructive-surface, var(--secondary, #27272a)); }}
  .card.accent-mcl {{ border-left: 3px solid var(--primary, #3b82f6); background: var(--accent-surface, var(--secondary, #27272a)); }}
  .card.accent-portal {{ border-left: 3px solid var(--chart-4, var(--info, #a855f7)); }}
  .card-top {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    margin-bottom: 5px;
  }}
  .card-title {{
    font-size: 12.5px;
    font-weight: 600;
    line-height: 1.35;
  }}
  .card-body {{
    font-size: 12px;
    line-height: 1.45;
    color: var(--foreground, #f4f4f5);
    margin: 0;
  }}
  .card-sub {{
    font-size: 11px;
    line-height: 1.4;
    color: var(--muted-foreground, #a1a1aa);
    margin-top: 5px;
  }}
  .why-box {{
    margin-top: 6px;
    padding: 6px 8px;
    border-radius: 5px;
    background: var(--code-background, var(--card, #111114));
    border: 1px solid var(--border, #3f3f46);
    font-size: 11.5px;
    line-height: 1.42;
  }}
  .why-lbl {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 9.5px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--primary, #3b82f6);
    font-weight: 600;
    margin-right: 5px;
  }}
  .chips {{
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
    margin-top: 6px;
  }}
  .sb-bar-row {{
    display: flex;
    align-items: center;
    gap: 8px;
    margin-top: 6px;
  }}
  .sb-track {{
    flex: 1;
    height: 6px;
    border-radius: 999px;
    background: var(--code-background, var(--card, #111114));
    overflow: hidden;
  }}
  .sb-fill {{
    height: 100%;
    background: var(--success, #22c55e);
    border-radius: 999px;
  }}
  .filter-bar {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 12px;
  }}
  .search-input {{
    font-family: inherit;
    font-size: 12px;
    color: var(--foreground, #f4f4f5);
    background: var(--code-background, var(--secondary, #111114));
    border: 1px solid var(--border, #3f3f46);
    border-radius: calc(var(--radius, 10px) - 3px);
    padding: 5px 10px;
    min-width: 190px;
    outline: none;
  }}
  .search-input:focus {{ border-color: var(--ring, #3b82f6); }}
  pre.ws-body {{
    margin: 6px 0 0 0;
    padding: 8px 10px;
    border-radius: 6px;
    background: var(--code-background, var(--card, #111114));
    border: 1px solid var(--border, #3f3f46);
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11px;
    line-height: 1.45;
    white-space: pre-wrap;
    word-break: break-word;
    color: var(--foreground, #f4f4f5);
    max-height: 180px;
    overflow-y: auto;
  }}
  .kg-triple {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11.5px;
    margin-bottom: 4px;
  }}
  .kg-ent {{
    font-weight: 600;
    color: var(--foreground, #f4f4f5);
  }}
  .kg-pred {{
    padding: 1px 6px;
    border-radius: 4px;
    background: var(--code-background, var(--card, #111114));
    border: 1px solid var(--border, #3f3f46);
    color: var(--primary, #3b82f6);
    font-size: 10.5px;
  }}
  .empty {{
    font-size: 12px;
    color: var(--muted-foreground, #a1a1aa);
    font-style: italic;
    padding: 6px 2px;
  }}
  @media (max-width: 600px) {{
    .guard-scroll {{
    max-height: 320px;
    overflow-y: auto;
    padding-right: 3px;
  }}
  .grid-2 {{ grid-template-columns: 1fr; }}
    .metrics {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
  }}
</style>
</head>
<body>
<div class="wrap">
  <!-- Cockpit Header -->
  <div class="box">
    <div class="top-row">
      <div class="title-block">
        <div class="title-line" id="hdrTitle">{title_esc}</div>
        <div class="meta-row" id="hdrMeta"></div>
      </div>
      <div class="tabs">
        <button id="tabFrontier">Current Frontier</button>
        <button id="tabMemory">Memory Snapshot</button>
      </div>
    </div>
    <div class="prog-wrap" id="progWrap">
      <div class="prog-track"><div class="prog-fill" id="progFill" style="width:0%"></div></div>
      <span class="prog-lbl" id="progLbl">0 / 0 obligations</span>
    </div>
  </div>

  <!-- TAB 1: CURRENT FRONTIER HUD -->
  <div id="paneFrontier" class="stack">
    <div class="box" id="openOblBox">
      <div class="sec-hdr">
        <span class="sec-title">Active Frontier · Open Obligations</span>
        <span class="pill info" id="openCountBadge"></span>
      </div>
      <div class="stack" id="openOblList"></div>
    </div>

    <div class="box" id="steerBox">
      <div class="sec-hdr">
        <span class="sec-title">MCL Meta-Control Steering &amp; Next Kill-Test</span>
        <span class="pill" id="mclActionBadge"></span>
      </div>
      <div class="stack" id="steerBody"></div>
    </div>

    <div class="box" id="pmlBox">
      <div class="sec-hdr">
        <span class="sec-title">Live PML Hypothesis Candidates (Ranked by S_b)</span>
        <span class="pill ok" id="pmlCountBadge"></span>
      </div>
      <div class="stack" id="pmlList"></div>
    </div>

    <div class="grid-2">
      <div class="box">
        <div class="sec-hdr">
          <span class="sec-title">Guarding Hard NML Walls</span>
          <span class="pill warn" id="wallCountBadge"></span>
        </div>
        <div class="stack guard-scroll" id="wallList"></div>
      </div>
      <div class="box">
        <div class="sec-hdr">
          <span class="sec-title">Recent LFL Dead Ends (Do Not Repeat)</span>
          <span class="pill err" id="lflCountBadge"></span>
        </div>
        <div class="stack guard-scroll" id="lflList"></div>
      </div>
    </div>

    <div class="box" id="portalBox">
      <div class="sec-hdr">
        <span class="sec-title">Active Cross-Domain Portals</span>
        <span class="pill portal" id="portalCountBadge"></span>
      </div>
      <div class="stack" id="portalList"></div>
    </div>
  </div>

  <!-- TAB 2: MEMORY SNAPSHOT -->
  <div id="paneMemory" class="stack hidden">
    <div class="box">
      <div class="metrics" id="memMetrics"></div>
      <div class="filter-bar">
        <div class="tabs" id="scopeFilters">
          <button data-scope="all" class="active-tab">All</button>
          <button data-scope="project">Project</button>
          <button data-scope="global">Global</button>
          <button data-scope="thread">Thread</button>
          <button data-scope="bookmarks">Bookmarks</button>
        </div>
        <input id="memSearch" class="search-input" type="text" placeholder="Filter memories, KG, working set…" />
      </div>

      <div class="stack">
        <div>
          <div class="sec-hdr">
            <span class="sec-title">Working Set Files (Active Scratchpad &amp; Decisions)</span>
            <span class="pill" id="wsBadge"></span>
          </div>
          <div class="stack" id="wsList"></div>
        </div>

        <div>
          <div class="sec-hdr">
            <span class="sec-title">Bi-Temporal Knowledge Graph Facts</span>
            <span class="pill ok" id="kgBadge"></span>
          </div>
          <div class="stack" id="kgList"></div>
        </div>

        <div>
          <div class="sec-hdr">
            <span class="sec-title">Scoped Memories &amp; Verbatim Bookmarks</span>
            <span class="pill info" id="memBadge"></span>
          </div>
          <div class="stack" id="memList"></div>
        </div>

        <div>
          <div class="sec-hdr">
            <span class="sec-title">Idle Dreaming-Lite Proposals</span>
            <span class="pill portal" id="dreamBadge"></span>
          </div>
          <div class="stack" id="dreamList"></div>
        </div>
      </div>
    </div>
  </div>
</div>

<script>
const DATA = {payload_json};
const F = DATA.frontier;
const M = DATA.memory;

let activeTab = DATA.initial_tab || "frontier";
let activeScope = "all";
let searchQuery = "";

function el(tag, cls, text) {{
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
}}

function pill(text, kind) {{
  return el("span", "pill" + (kind ? " " + kind : ""), text);
}}

// Header & Progress
const hdrMeta = document.getElementById("hdrMeta");
hdrMeta.appendChild(pill(DATA.project_id));
if (F.has_goal && F.goal) {{
  hdrMeta.appendChild(pill(F.goal.goal_id));
  hdrMeta.appendChild(pill(`${{F.goal.status}} · rev ${{F.goal.revision}}`, F.goal.status === "closed" ? "ok" : "info"));
  hdrMeta.appendChild(pill(F.goal.binding_constraint));
  document.getElementById("progFill").style.width = `${{F.progress.percent}}%`;
  document.getElementById("progLbl").textContent = `${{F.progress.discharged}} / ${{F.progress.total}} obligations (${{F.progress.percent}}%)`;
}} else {{
  hdrMeta.appendChild(pill("memory snapshot", "info"));
  document.getElementById("progWrap").classList.add("hidden");
  document.getElementById("tabFrontier").classList.add("hidden");
}}

// Render Frontier Tab
function renderFrontier() {{
  if (!F.has_goal) return;

  // 1. Open obligations
  const oblList = document.getElementById("openOblList");
  oblList.innerHTML = "";
  document.getElementById("openCountBadge").textContent = `${{F.open_obligations.length}} open`;
  if (!F.open_obligations.length) {{
    oblList.appendChild(el("div", "empty", "All mandatory obligations are discharged."));
  }} else {{
    F.open_obligations.forEach(o => {{
      const c = el("div", "card accent-info");
      const top = el("div", "card-top");
      top.appendChild(el("div", "card-title", o.title));
      const tags = el("div", "meta-row");
      tags.appendChild(pill(`${{o.status}} / ${{o.proof_status}}`, "info"));
      tags.appendChild(pill(o.criticality));
      tags.appendChild(pill(o.obligation_id));
      top.appendChild(tags);
      c.appendChild(top);
      const wb = el("div", "why-box");
      wb.appendChild(el("span", "why-lbl", "Why next:"));
      wb.appendChild(document.createTextNode(o.why_chosen));
      c.appendChild(wb);
      c.appendChild(el("div", "card-sub", `Kill-test / falsification: ${{o.falsification_condition}}`));
      oblList.appendChild(c);
    }});
  }}

  // 2. MCL Steering & Next Intervention
  const steerBody = document.getElementById("steerBody");
  steerBody.innerHTML = "";
  const mcl = F.mcl_steering;
  const ni = F.next_intervention;
  const mclBadge = document.getElementById("mclActionBadge");
  if (mcl && mcl.recommended_action) {{
    mclBadge.textContent = `MCL: ${{mcl.recommended_action}}`;
    mclBadge.className = "pill info";
  }} else {{
    mclBadge.textContent = "checkpoint";
  }}

  if (ni && ni.intervention) {{
    const c = el("div", "card accent-mcl");
    const top = el("div", "card-top");
    top.appendChild(el("div", "card-title", "Next Planned Intervention"));
    top.appendChild(pill(ni.executed ? "executed" : "queued", ni.executed ? "ok" : "info"));
    c.appendChild(top);
    c.appendChild(el("p", "card-body", ni.intervention));
    if (ni.observable_result) {{
      c.appendChild(el("div", "card-sub", `Observable kill-test: ${{ni.observable_result}}`));
    }}
    steerBody.appendChild(c);
  }}

  if (mcl) {{
    const c = el("div", "card");
    const top = el("div", "card-top");
    top.appendChild(el("div", "card-title", "MCL-Lite Meta-Control Reflection"));
    top.appendChild(pill(mcl.policy_source || "policy"));
    c.appendChild(top);
    if (mcl.guidance) c.appendChild(el("p", "card-body", mcl.guidance));
    if ((mcl.preferred_operators || []).length || (mcl.deprioritized_operators || []).length) {{
      const chips = el("div", "chips");
      (mcl.preferred_operators || []).forEach(op => chips.appendChild(pill(`+ try ${{op}}`, "ok")));
      (mcl.deprioritized_operators || []).slice(0, 4).forEach(op => chips.appendChild(pill(`- avoid ${{op}}`, "err")));
      c.appendChild(chips);
    }}
    steerBody.appendChild(c);
  }}

  if (!steerBody.children.length) {{
    steerBody.appendChild(el("div", "empty", `Cheapest kill-test: ${{F.goal.cheapest_kill_test}}`));
  }}

  // 3. PML Candidates
  const pmlList = document.getElementById("pmlList");
  pmlList.innerHTML = "";
  document.getElementById("pmlCountBadge").textContent = `${{F.pml_branches.length}} active`;
  if (!F.pml_branches.length) {{
    pmlList.appendChild(el("div", "empty", "No live PML branches currently active."));
  }} else {{
    const maxSb = Math.max(1.0, ...F.pml_branches.map(b => b.score_sb));
    F.pml_branches.forEach(b => {{
      const c = el("div", "card accent-ok");
      const top = el("div", "card-top");
      top.appendChild(el("div", "card-title", b.hypothesis));
      const tags = el("div", "meta-row");
      tags.appendChild(pill(b.operator, "ok"));
      tags.appendChild(pill(`S_b = ${{b.score_sb.toFixed(2)}}`));
      tags.appendChild(pill(b.branch_id));
      top.appendChild(tags);
      c.appendChild(top);
      const bar = el("div", "sb-bar-row");
      const tr = el("div", "sb-track");
      const pct = Math.max(8, Math.min(100, Math.round((Math.max(0, b.score_sb) / maxSb) * 100)));
      const fl = el("div", "sb-fill");
      fl.style.width = `${{pct}}%`;
      tr.appendChild(fl);
      bar.appendChild(tr);
      bar.appendChild(el("span", "prog-lbl", b.proof_status));
      c.appendChild(bar);
      const wb = el("div", "why-box");
      wb.appendChild(el("span", "why-lbl", "Why chosen:"));
      wb.appendChild(document.createTextNode(b.why_chosen));
      c.appendChild(wb);
      pmlList.appendChild(c);
    }});
  }}

  // 4. Hard NML Walls
  const wallList = document.getElementById("wallList");
  wallList.innerHTML = "";
  document.getElementById("wallCountBadge").textContent = `${{F.hard_walls.length}} hard`;
  if (!F.hard_walls.length) {{
    wallList.appendChild(el("div", "empty", "No Hard NML walls locked yet."));
  }} else {{
    F.hard_walls.forEach(w => {{
      const c = el("div", "card accent-warn");
      const top = el("div", "card-top");
      top.appendChild(pill(w.wall_id, "warn"));
      top.appendChild(pill(w.provenance));
      c.appendChild(top);
      c.appendChild(el("p", "card-body", w.statement));
      wallList.appendChild(c);
    }});
  }}

  // 5. Recent LFL Dead Ends
  const lflList = document.getElementById("lflList");
  lflList.innerHTML = "";
  document.getElementById("lflCountBadge").textContent = `${{F.recent_lfl.length}} killed`;
  if (!F.recent_lfl.length) {{
    lflList.appendChild(el("div", "empty", "No refuted LFL branches yet."));
  }} else {{
    F.recent_lfl.forEach(b => {{
      const c = el("div", "card accent-err");
      const top = el("div", "card-top");
      top.appendChild(pill(b.operator, "err"));
      top.appendChild(pill(b.branch_id));
      c.appendChild(top);
      c.appendChild(el("p", "card-body", b.hypothesis));
      if (b.dead_end_reason) {{
        c.appendChild(el("div", "card-sub", `Killed by: ${{b.dead_end_reason}}`));
      }}
      lflList.appendChild(c);
    }});
  }}

  // 6. Active Portals
  const portalBox = document.getElementById("portalBox");
  const portalList = document.getElementById("portalList");
  portalList.innerHTML = "";
  document.getElementById("portalCountBadge").textContent = `${{F.portals.length}} active`;
  if (!F.portals.length) {{
    portalBox.classList.add("hidden");
  }} else {{
    portalBox.classList.remove("hidden");
    F.portals.forEach(p => {{
      const c = el("div", "card accent-portal");
      const top = el("div", "card-top");
      top.appendChild(el("div", "card-title", `${{p.domain_a}} <-> ${{p.domain_b}}`));
      const tags = el("div", "meta-row");
      tags.appendChild(pill(p.status, "portal"));
      tags.appendChild(pill(`n_ind=${{p.n_independent}} · H=${{p.hardness.toFixed(3)}} · I_RE=${{p.i_re.toFixed(2)}}`));
      top.appendChild(tags);
      c.appendChild(top);
      portalList.appendChild(c);
    }});
  }}
}}

// Render Memory Snapshot Tab
function renderMemory() {{
  const c = M.counts;
  const metrics = document.getElementById("memMetrics");
  metrics.innerHTML = "";
  [
    ["Memories", c.active_memories],
    ["Bookmarks", c.bookmarks],
    ["Working Set", c.working_set_files],
    ["KG Active", `${{c.kg_active}} / ${{c.kg_total}}`],
    ["Dreams", `${{c.dreams_pending}} pending`],
    ["Tombstones", c.soft_deleted],
  ].forEach(([lbl, val]) => {{
    const m = el("div", "metric");
    m.appendChild(el("div", "metric-label", lbl));
    m.appendChild(el("div", "metric-val", val));
    metrics.appendChild(m);
  }});

  const q = searchQuery.trim().toLowerCase();
  const matchQ = (...parts) => !q || parts.some(p => String(p || "").toLowerCase().includes(q));

  // Working Set
  const wsFiltered = M.working_set.filter(w =>
    (activeScope === "all" || activeScope === w.scope) && matchQ(w.filename, w.content, w.scope)
  );
  document.getElementById("wsBadge").textContent = `${{wsFiltered.length}} file(s)`;
  const wsList = document.getElementById("wsList");
  wsList.innerHTML = "";
  if (!wsFiltered.length) {{
    wsList.appendChild(el("div", "empty", "No matching Working Set files."));
  }} else {{
    wsFiltered.forEach(w => {{
      const card = el("div", "card accent-info");
      const top = el("div", "card-top");
      top.appendChild(el("div", "card-title", `${{w.scope}}/${{w.filename}}`));
      top.appendChild(pill(w.scope_id));
      card.appendChild(top);
      card.appendChild(el("pre", "ws-body", w.content));
      wsList.appendChild(card);
    }});
  }}

  // KG Facts
  const kgFiltered = M.kg_edges.filter(e =>
    (activeScope === "all" || activeScope === "project") &&
    matchQ(e.from_entity, e.predicate, e.to_entity, e.source_excerpt, e.truth_status)
  );
  document.getElementById("kgBadge").textContent = `${{kgFiltered.length}} fact(s)`;
  const kgList = document.getElementById("kgList");
  kgList.innerHTML = "";
  if (!kgFiltered.length) {{
    kgList.appendChild(el("div", "empty", "No matching Knowledge Graph facts."));
  }} else {{
    kgFiltered.forEach(e => {{
      const isAct = e.truth_status === "active";
      const card = el("div", "card " + (isAct ? "accent-ok" : "accent-warn"));
      const top = el("div", "card-top");
      const tr = el("div", "kg-triple");
      tr.appendChild(el("span", "kg-ent", e.from_entity));
      tr.appendChild(el("span", "kg-pred", e.predicate));
      tr.appendChild(el("span", "kg-ent", e.to_entity));
      top.appendChild(tr);
      const tags = el("div", "meta-row");
      tags.appendChild(pill(e.truth_status, isAct ? "ok" : "warn"));
      tags.appendChild(pill(`conf ${{Number(e.confidence).toFixed(2)}}`));
      top.appendChild(tags);
      card.appendChild(top);
      card.appendChild(el("div", "card-sub", `Verbatim span: "${{e.source_excerpt}}"`));
      kgList.appendChild(card);
    }});
  }}

  // Scoped Memories & Bookmarks
  const memFiltered = M.memories.filter(m => {{
    if (activeScope === "bookmarks" && !m.is_bookmark) return false;
    if (["project", "global", "thread"].includes(activeScope) && m.scope !== activeScope) return false;
    return matchQ(m.title, m.content_text, m.item_type, m.scope, m.source_ref);
  }});
  document.getElementById("memBadge").textContent = `${{memFiltered.length}} item(s)`;
  const memList = document.getElementById("memList");
  memList.innerHTML = "";
  if (!memFiltered.length) {{
    memList.appendChild(el("div", "empty", "No scoped memory items match this filter yet (use memory_remember to persist project/global notes)."));
  }} else {{
    memFiltered.forEach(m => {{
      const card = el("div", "card " + (m.is_bookmark ? "accent-portal" : "accent-info"));
      const top = el("div", "card-top");
      top.appendChild(el("div", "card-title", (m.is_bookmark ? "★ " : "") + m.title));
      const tags = el("div", "meta-row");
      if (m.is_bookmark) tags.appendChild(pill("BOOKMARK", "portal"));
      tags.appendChild(pill(`${{m.scope}} / ${{m.item_type}}`, "info"));
      tags.appendChild(pill(`imp ${{Number(m.importance).toFixed(2)}} · hits ${{m.access_count}}`));
      top.appendChild(tags);
      card.appendChild(top);
      card.appendChild(el("p", "card-body", m.content_text));
      card.appendChild(el("div", "card-sub", `ref: ${{m.source_ref}} · ${{m.memory_id}}`));
      memList.appendChild(card);
    }});
  }}

  // Dream Proposals
  const dreamFiltered = M.dreams.filter(d =>
    (activeScope === "all" || activeScope === "project") && matchQ(d.title, d.kind, d.status)
  );
  document.getElementById("dreamBadge").textContent = `${{dreamFiltered.length}} proposal(s)`;
  const dreamList = document.getElementById("dreamList");
  dreamList.innerHTML = "";
  if (!dreamFiltered.length) {{
    dreamList.appendChild(el("div", "empty", "No pending Idle Dreaming-Lite proposals."));
  }} else {{
    dreamFiltered.forEach(d => {{
      const card = el("div", "card accent-portal");
      const top = el("div", "card-top");
      top.appendChild(el("div", "card-title", d.title));
      const tags = el("div", "meta-row");
      tags.appendChild(pill(d.status, d.status === "pending" ? "warn" : "ok"));
      tags.appendChild(pill(d.kind, "portal"));
      tags.appendChild(pill(d.proposal_id));
      top.appendChild(tags);
      card.appendChild(top);
      if ((d.evidence_refs || []).length) {{
        card.appendChild(el("div", "card-sub", `Evidence refs: ${{d.evidence_refs.join(", ")}}`));
      }}
      dreamList.appendChild(card);
    }});
  }}
}}

function setTab(tab) {{
  activeTab = tab;
  const isF = tab === "frontier" && F.has_goal;
  document.getElementById("paneFrontier").classList.toggle("hidden", !isF);
  document.getElementById("paneMemory").classList.toggle("hidden", isF);
  document.getElementById("tabFrontier").classList.toggle("active-tab", isF);
  document.getElementById("tabMemory").classList.toggle("active-tab", !isF);
}}

document.getElementById("tabFrontier").addEventListener("click", () => setTab("frontier"));
document.getElementById("tabMemory").addEventListener("click", () => setTab("memory"));

document.querySelectorAll("#scopeFilters button").forEach(btn => {{
  btn.addEventListener("click", () => {{
    activeScope = btn.dataset.scope;
    document.querySelectorAll("#scopeFilters button").forEach(b => b.classList.toggle("active-tab", b === btn));
    renderMemory();
  }});
}});

document.getElementById("memSearch").addEventListener("input", (ev) => {{
  searchQuery = ev.target.value || "";
  renderMemory();
}});

renderFrontier();
renderMemory();
setTab(activeTab);
</script>
</body>
</html>
"""


def render_takeover_card_html(data: dict[str, Any], *, actor: str = "") -> str:
    """Render a compact, high-signal Takeover Ingestion Card confirming context handoff."""
    f = data["frontier"]
    m = data["memory"]
    g = f.get("goal") or {}
    prev_actor = g.get("last_actor") or "previous session"
    new_actor = (actor or "").strip() or "current session"
    payload = {
        "project_id": data["project_id"],
        "goal_id": data["goal_id"],
        "goal_title": data["goal_title"],
        "prev_actor": prev_actor,
        "new_actor": new_actor,
        "frontier": f,
        "memory": {
            "counts": m["counts"],
            "ws_names": [f"{w['scope']}/{w['filename']}" for w in m["working_set"]],
            "kg_preview": [
                f"{e['from_entity']} {e['predicate']} {e['to_entity']}"
                for e in m["kg_edges"]
                if e["truth_status"] == "active"
            ][:3],
            "bookmarks": [x["title"] for x in m["memories"] if x["is_bookmark"]][:3],
        },
    }
    payload_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    title_esc = (
        str(data["goal_title"])
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>LATTICE-BRAIN Takeover Ingested — {title_esc}</title>
<style>
  *, *::before, *::after {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    font-family: var(--font-sans, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif);
    color: var(--foreground, #f4f4f5);
    background: transparent;
  }}
  .card-shell {{
    width: 100%;
    background: var(--card, #18181b);
    border: 1px solid var(--border, #27272a);
    border-top: 3px solid var(--success, #22c55e);
    border-radius: var(--radius, 10px);
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }}
  .banner {{
    display: flex;
    flex-wrap: wrap;
    align-items: flex-start;
    justify-content: space-between;
    gap: 10px;
  }}
  .banner-left {{
    display: flex;
    flex-direction: column;
    gap: 5px;
    min-width: 0;
  }}
  .kicker-row {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    width: 100%;
  }}
  .kicker-left {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
  }}
  .kicker {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--success, #22c55e);
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }}
  .dot {{
    width: 7px;
    height: 7px;
    border-radius: 999px;
    background: var(--success, #22c55e);
    display: inline-block;
  }}
  .title {{
    font-size: 14.5px;
    font-weight: 600;
    line-height: 1.3;
  }}
  .handoff-pill {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 10.5px;
    padding: 3px 8px;
    border-radius: 999px;
    background: var(--accent-surface, var(--secondary, #27272a));
    border: 1px solid var(--primary, #3b82f6);
    color: var(--foreground, #f4f4f5);
    white-space: nowrap;
  }}
  .pill {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 10px;
    padding: 2px 6px;
    border-radius: 999px;
    border: 1px solid var(--border, #3f3f46);
    background: var(--secondary, #27272a);
    color: var(--foreground, #f4f4f5);
  }}
  .pill.ok {{ border-color: var(--success, #22c55e); color: var(--success, #22c55e); }}
  .pill.warn {{ border-color: var(--warning, #f59e0b); color: var(--warning, #f59e0b); background: var(--warning-surface, var(--secondary, #27272a)); }}
  .pill.err {{ border-color: var(--destructive, #ef4444); color: var(--destructive, #ef4444); background: var(--destructive-surface, var(--secondary, #27272a)); }}
  .pill.info {{ border-color: var(--info, #3b82f6); color: var(--info, #3b82f6); }}
  .pill.portal {{ border-color: var(--chart-4, var(--info, #a855f7)); color: var(--chart-4, var(--info, #a855f7)); }}
  .prog-row {{
    display: flex;
    align-items: center;
    gap: 10px;
  }}
  .prog-track {{
    flex: 1;
    height: 6px;
    border-radius: 999px;
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    overflow: hidden;
  }}
  .prog-fill {{
    height: 100%;
    background: var(--success, #22c55e);
    border-radius: 999px;
  }}
  .prog-lbl {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11px;
    color: var(--muted-foreground, #a1a1aa);
    white-space: nowrap;
  }}
  .stats {{
    display: grid;
    grid-template-columns: repeat(6, minmax(0, 1fr));
    gap: 7px;
  }}
  .stat {{
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    border-radius: calc(var(--radius, 10px) - 3px);
    padding: 6px 8px;
  }}
  .stat-k {{
    font-size: 9.5px;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted-foreground, #a1a1aa);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .stat-v {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 13px;
    font-weight: 600;
    margin-top: 2px;
  }}
  .grid-2 {{
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }}
  .panel {{
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    border-radius: calc(var(--radius, 10px) - 3px);
    padding: 11px 12px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }}
  .panel.action {{ border-left: 3px solid var(--info, #3b82f6); }}
  .panel.guard {{ border-left: 3px solid var(--warning, #f59e0b); }}
  .panel-hdr {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
  }}
  .panel-hdr .pill {{
    white-space: nowrap;
    flex-shrink: 0;
  }}
  .portal-box {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 10.5px;
    line-height: 1.38;
    padding: 5px 8px;
    border-radius: 6px;
    border: 1px solid var(--chart-4, var(--info, #a855f7));
    color: var(--chart-4, var(--info, #a855f7));
    background: var(--code-background, var(--card, #111114));
  }}
  .panel-hdr h4 {{
    margin: 0;
    font-size: 10.5px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--muted-foreground, #a1a1aa);
  }}
  .item-title {{
    font-size: 12.5px;
    font-weight: 600;
    line-height: 1.35;
  }}
  .item-text {{
    font-size: 11.5px;
    line-height: 1.44;
    color: var(--foreground, #f4f4f5);
    margin: 0;
  }}
  .item-sub {{
    font-size: 11px;
    line-height: 1.4;
    color: var(--muted-foreground, #a1a1aa);
  }}
  .sub-box {{
    background: var(--code-background, var(--card, #111114));
    border: 1px solid var(--border, #3f3f46);
    border-radius: 6px;
    padding: 7px 9px;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }}
  .chips {{
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }}
  ul.guard-list {{
    margin: 0;
    padding: 0 0 0 15px;
    display: flex;
    flex-direction: column;
    gap: 5px;
    font-size: 11.5px;
    line-height: 1.4;
  }}
  ul.guard-list li {{
    color: var(--foreground, #f4f4f5);
  }}
  .foot {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding-top: 8px;
    border-top: 1px solid var(--border, #27272a);
    font-size: 11px;
    color: var(--muted-foreground, #a1a1aa);
  }}
  .foot-chips {{
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
    align-items: center;
  }}
  @media (max-width: 600px) {{
    .stats {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    .grid-2 {{ grid-template-columns: 1fr; }}
  }}
</style>
</head>
<body>
<div class="card-shell">
  <div class="banner">
    <div class="banner-left" style="width:100%">
      <div class="kicker-row">
        <div class="kicker-left">
          <span class="kicker"><span class="dot"></span>Takeover Ingested</span>
          <span class="pill" id="pProj"></span>
          <span class="pill" id="pGoal"></span>
          <span class="pill info" id="pRev"></span>
        </div>
        <span class="handoff-pill" id="handoffBadge"></span>
      </div>
      <div class="title" id="tTitle">{title_esc}</div>
    </div>
  </div>

  <div class="prog-row" id="progRow">
    <div class="prog-track"><div class="prog-fill" id="progFill" style="width:0%"></div></div>
    <span class="prog-lbl" id="progLbl"></span>
  </div>

  <div class="stats" id="statsRow"></div>

  <div class="grid-2">
    <div class="panel action">
      <div class="panel-hdr">
        <h4>Active Next Step &amp; Steering</h4>
        <span class="pill info" id="mclPill"></span>
      </div>
      <div id="nextBody" style="display:flex;flex-direction:column;gap:8px;"></div>
    </div>

    <div class="panel guard">
      <div class="panel-hdr">
        <h4>Inherited Guardrails (Do Not Violate)</h4>
        <span class="pill warn" id="guardPill"></span>
      </div>
      <div id="guardBody" style="display:flex;flex-direction:column;gap:8px;"></div>
    </div>
  </div>

  <div class="foot">
    <div class="foot-chips" id="memChips"></div>
    <span id="footHint">Run /lattice-brain tree or /lattice-brain memory to expand</span>
  </div>
</div>

<script>
const D = {payload_json};
const F = D.frontier;
const M = D.memory;
const G = F.goal || {{}};

function el(tag, cls, text) {{
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
}}
function trunc(s, n) {{
  s = String(s || "").trim();
  return s.length <= n ? s : s.slice(0, n - 1).trimEnd() + "…";
}}

document.getElementById("pProj").textContent = D.project_id;
document.getElementById("pGoal").textContent = D.goal_id || "memory-only";
document.getElementById("pRev").textContent = F.has_goal ? `${{G.status}} · rev ${{G.revision}}` : "no active goal";
document.getElementById("handoffBadge").textContent = `${{D.prev_actor}} → ${{D.new_actor}}`;

if (F.has_goal) {{
  document.getElementById("progFill").style.width = `${{F.progress.percent}}%`;
  document.getElementById("progLbl").textContent = `${{F.progress.discharged}} / ${{F.progress.total}} discharged (${{F.progress.percent}}%)`;
}} else {{
  document.getElementById("progRow").style.display = "none";
}}

// Stats strip
const statsRow = document.getElementById("statsRow");
[
  ["Open Obls", F.open_obligations.length],
  ["Hard Walls", F.hard_walls.length],
  ["LFL Killed", F.recent_lfl.length],
  ["Portals", F.portals.length],
  ["Working Set", M.counts.working_set_files],
  ["KG / Mem", `${{M.counts.kg_active}} / ${{M.counts.active_memories}}`],
].forEach(([k, v]) => {{
  const s = el("div", "stat");
  s.appendChild(el("div", "stat-k", k));
  s.appendChild(el("div", "stat-v", v));
  statsRow.appendChild(s);
}});

// Left panel: Active Next Step & MCL Steering
const nextBody = document.getElementById("nextBody");
const mcl = F.mcl_steering;
document.getElementById("mclPill").textContent = mcl && mcl.recommended_action ? `MCL: ${{mcl.recommended_action}}` : (F.has_goal ? "ready" : "idle");

if (F.open_obligations.length) {{
  const o = F.open_obligations[0];
  nextBody.appendChild(el("div", "item-title", o.title));
  nextBody.appendChild(el("div", "item-sub", `Gate: ${{o.obligation_id}} (${{o.criticality}}) · kill: ${{trunc(o.falsification_condition, 110)}}`));
}} else if (F.has_goal) {{
  nextBody.appendChild(el("div", "item-title", "All mandatory obligations discharged."));
}} else {{
  nextBody.appendChild(el("div", "item-title", "No active goal — project memory loaded."));
}}

if (F.next_intervention && F.next_intervention.intervention) {{
  const sb = el("div", "sub-box");
  sb.appendChild(el("div", "stat-k", "Next Planned Intervention"));
  sb.appendChild(el("p", "item-text", trunc(F.next_intervention.intervention, 210)));
  if (F.next_intervention.observable_result) {{
    sb.appendChild(el("div", "item-sub", `Observable: ${{trunc(F.next_intervention.observable_result, 140)}}`));
  }}
  nextBody.appendChild(sb);
}}

if (mcl && ((mcl.preferred_operators || []).length || (mcl.deprioritized_operators || []).length)) {{
  const chips = el("div", "chips");
  (mcl.preferred_operators || []).slice(0, 3).forEach(op => chips.appendChild(el("span", "pill ok", `+ ${{op}}`)));
  (mcl.deprioritized_operators || []).slice(0, 3).forEach(op => chips.appendChild(el("span", "pill err", `- ${{op}}`)));
  nextBody.appendChild(chips);
}}

// Right panel: Inherited Guardrails
const guardBody = document.getElementById("guardBody");
document.getElementById("guardPill").textContent = `${{F.hard_walls.length}} walls · ${{F.recent_lfl.length}} LFL`;

if (F.hard_walls.length) {{
  const ul = el("ul", "guard-list");
  F.hard_walls.slice(0, 3).forEach(w => {{
    ul.appendChild(el("li", "", trunc(w.statement, 105)));
  }});
  guardBody.appendChild(ul);
  if (F.hard_walls.length > 3) {{
    guardBody.appendChild(el("div", "item-sub", `+ ${{F.hard_walls.length - 3}} more Hard NML walls active in pre-filter`));
  }}
}} else {{
  guardBody.appendChild(el("div", "item-sub", "No Hard NML walls locked yet."));
}}

if (F.recent_lfl.length) {{
  const sb = el("div", "sub-box");
  sb.appendChild(el("div", "stat-k", "Latest Dead End Avoided (LFL)"));
  const b = F.recent_lfl[0];
  sb.appendChild(el("p", "item-text", `[${{b.operator}}] ${{trunc(b.hypothesis, 120)}}`));
  guardBody.appendChild(sb);
}}

if (F.portals.length) {{
  const p = F.portals[0];
  guardBody.appendChild(el("div", "portal-box", `Portal (${{p.status}}): ${{p.domain_a}} <-> ${{p.domain_b}} · H=${{p.hardness.toFixed(2)}}`));
}}

// Footer memory ingestion chips
const memChips = document.getElementById("memChips");
memChips.appendChild(el("span", "", "Loaded:"));
(M.ws_names || []).forEach(fn => memChips.appendChild(el("span", "pill", fn)));
if (M.counts.kg_active > 0) memChips.appendChild(el("span", "pill ok", `${{M.counts.kg_active}} KG facts`));
if (M.counts.bookmarks > 0) memChips.appendChild(el("span", "pill portal", `${{M.counts.bookmarks}} bookmarks`));
if (M.counts.dreams_pending > 0) memChips.appendChild(el("span", "pill warn", `${{M.counts.dreams_pending}} dream pending`));
</script>
</body>
</html>
"""


def render_update_card_html(data: dict[str, Any]) -> str:
    """Render a compact, high-signal State Update Pulse Card ('where we stand & what just changed')."""
    f = data["frontier"]
    m = data["memory"]
    g = f.get("goal") or {}
    payload = {
        "project_id": data["project_id"],
        "goal_id": data["goal_id"],
        "goal_title": data["goal_title"],
        "frontier": f,
        "memory_counts": m["counts"],
        "ws_names": [f"{w['scope']}/{w['filename']}" for w in m["working_set"]],
        "recent_activity": data.get("recent_activity") or [],
    }
    payload_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    title_esc = (
        str(data["goal_title"])
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>LATTICE-BRAIN State Update — {title_esc}</title>
<style>
  *, *::before, *::after {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    font-family: var(--font-sans, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif);
    color: var(--foreground, #f4f4f5);
    background: transparent;
  }}
  .shell {{
    width: 100%;
    background: var(--card, #18181b);
    border: 1px solid var(--border, #27272a);
    border-top: 3px solid var(--info, #3b82f6);
    border-radius: var(--radius, 10px);
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }}
  .shell.is-done {{ border-top-color: var(--success, #22c55e); }}
  .kicker-row {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
  }}
  .kicker-left {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
  }}
  .kicker {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--info, #3b82f6);
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }}
  .shell.is-done .kicker {{ color: var(--success, #22c55e); }}
  .dot {{
    width: 7px;
    height: 7px;
    border-radius: 999px;
    background: currentColor;
    display: inline-block;
  }}
  .title {{
    font-size: 14.5px;
    font-weight: 600;
    line-height: 1.3;
    margin-top: 4px;
  }}
  .pill {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 10px;
    padding: 2px 6px;
    border-radius: 999px;
    border: 1px solid var(--border, #3f3f46);
    background: var(--secondary, #27272a);
    color: var(--foreground, #f4f4f5);
    white-space: nowrap;
  }}
  .pill.ok {{ border-color: var(--success, #22c55e); color: var(--success, #22c55e); }}
  .pill.warn {{ border-color: var(--warning, #f59e0b); color: var(--warning, #f59e0b); background: var(--warning-surface, var(--secondary, #27272a)); }}
  .pill.err {{ border-color: var(--destructive, #ef4444); color: var(--destructive, #ef4444); background: var(--destructive-surface, var(--secondary, #27272a)); }}
  .pill.info {{ border-color: var(--info, #3b82f6); color: var(--info, #3b82f6); }}
  .pill.portal {{ border-color: var(--chart-4, var(--info, #a855f7)); color: var(--chart-4, var(--info, #a855f7)); }}
  .prog-row {{
    display: flex;
    align-items: center;
    gap: 10px;
  }}
  .prog-track {{
    flex: 1;
    height: 7px;
    border-radius: 999px;
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    overflow: hidden;
  }}
  .prog-fill {{
    height: 100%;
    background: var(--success, #22c55e);
    border-radius: 999px;
  }}
  .prog-lbl {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11px;
    color: var(--muted-foreground, #a1a1aa);
    white-space: nowrap;
  }}
  .stats {{
    display: grid;
    grid-template-columns: repeat(6, minmax(0, 1fr));
    gap: 7px;
  }}
  .stat {{
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    border-radius: calc(var(--radius, 10px) - 3px);
    padding: 6px 8px;
  }}
  .stat-k {{
    font-size: 9.5px;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted-foreground, #a1a1aa);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .stat-v {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 13px;
    font-weight: 600;
    margin-top: 2px;
  }}
  .feed-box {{
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    border-radius: calc(var(--radius, 10px) - 3px);
    padding: 11px 12px;
    display: flex;
    flex-direction: column;
    gap: 7px;
  }}
  .sec-hdr {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
  }}
  .sec-hdr h4 {{
    margin: 0;
    font-size: 10.5px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--muted-foreground, #a1a1aa);
  }}
  .feed-row {{
    display: flex;
    align-items: baseline;
    gap: 7px;
    font-size: 11.5px;
    line-height: 1.4;
    padding: 4px 0;
    border-top: 1px solid var(--border, #27272a);
  }}
  .feed-row:first-of-type {{ border-top: none; padding-top: 0; }}
  .feed-text {{
    flex: 1;
    color: var(--foreground, #f4f4f5);
    min-width: 0;
  }}
  .feed-meta {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 10px;
    color: var(--muted-foreground, #a1a1aa);
    white-space: nowrap;
  }}
  .grid-2 {{
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }}
  .panel {{
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    border-radius: calc(var(--radius, 10px) - 3px);
    padding: 11px 12px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }}
  .panel.next {{ border-left: 3px solid var(--info, #3b82f6); }}
  .panel.wins {{ border-left: 3px solid var(--success, #22c55e); }}
  .item-title {{
    font-size: 12.5px;
    font-weight: 600;
    line-height: 1.35;
  }}
  .item-text {{
    font-size: 11.5px;
    line-height: 1.44;
    color: var(--foreground, #f4f4f5);
    margin: 0;
  }}
  .item-sub {{
    font-size: 11px;
    line-height: 1.4;
    color: var(--muted-foreground, #a1a1aa);
  }}
  .sub-box {{
    background: var(--code-background, var(--card, #111114));
    border: 1px solid var(--border, #3f3f46);
    border-radius: 6px;
    padding: 7px 9px;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }}
  .chips {{
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }}
  .win-row {{
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 6px;
    font-size: 11.5px;
    line-height: 1.38;
  }}
  .foot {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding-top: 8px;
    border-top: 1px solid var(--border, #27272a);
    font-size: 11px;
    color: var(--muted-foreground, #a1a1aa);
  }}
  @media (max-width: 600px) {{
    .stats {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    .grid-2 {{ grid-template-columns: 1fr; }}
  }}
</style>
</head>
<body>
<div class="shell" id="shell">
  <div>
    <div class="kicker-row">
      <div class="kicker-left">
        <span class="kicker" id="kicker"><span class="dot"></span>State Update</span>
        <span class="pill" id="pProj"></span>
        <span class="pill" id="pGoal"></span>
        <span class="pill info" id="pStatus"></span>
      </div>
      <span class="pill" id="pUpdated"></span>
    </div>
    <div class="title">{title_esc}</div>
  </div>

  <div class="prog-row" id="progRow">
    <div class="prog-track"><div class="prog-fill" id="progFill" style="width:0%"></div></div>
    <span class="prog-lbl" id="progLbl"></span>
  </div>

  <div class="stats" id="statsRow"></div>

  <div class="feed-box">
    <div class="sec-hdr">
      <h4>What Changed Recently</h4>
      <span class="pill" id="feedCount"></span>
    </div>
    <div id="feedList"></div>
  </div>

  <div class="grid-2">
    <div class="panel next">
      <div class="sec-hdr">
        <h4>Open Blocker &amp; Next Move</h4>
        <span class="pill info" id="mclPill"></span>
      </div>
      <div id="nextBody" style="display:flex;flex-direction:column;gap:7px;"></div>
    </div>

    <div class="panel wins">
      <div class="sec-hdr">
        <h4>Latest Verified Wins</h4>
        <span class="pill ok" id="winsPill"></span>
      </div>
      <div id="winsBody" style="display:flex;flex-direction:column;gap:6px;"></div>
    </div>
  </div>

  <div class="foot">
    <div class="chips" id="footChips"></div>
    <span>/lattice-brain tree · /lattice-brain memory · /lattice-brain reflect</span>
  </div>
</div>

<script>
const D = {payload_json};
const F = D.frontier;
const G = F.goal || {{}};
const MC = D.memory_counts;
const ACT = D.recent_activity || [];

function el(tag, cls, text) {{
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
}}
function trunc(s, n) {{
  s = String(s || "").trim();
  return s.length <= n ? s : s.slice(0, n - 1).trimEnd() + "…";
}}
function shortTime(iso) {{
  if (!iso) return "";
  return String(iso).replace("T", " ").slice(0, 16) + "Z";
}}

if (G.terminal_outcome === "verified_conclusion") {{
  document.getElementById("shell").classList.add("is-done");
}}
document.getElementById("pProj").textContent = D.project_id;
document.getElementById("pGoal").textContent = D.goal_id || "memory-only";
document.getElementById("pStatus").textContent = F.has_goal ? `${{G.status}} · rev ${{G.revision}}` : "no active goal";
const lastTs = (ACT[0] && ACT[0].at) || G.updated_at || "";
document.getElementById("pUpdated").textContent = lastTs ? `updated ${{shortTime(lastTs)}}` : "live";

if (F.has_goal) {{
  document.getElementById("progFill").style.width = `${{F.progress.percent}}%`;
  document.getElementById("progLbl").textContent = `${{F.progress.discharged}} / ${{F.progress.total}} discharged (${{F.progress.percent}}%)`;
}} else {{
  document.getElementById("progRow").style.display = "none";
}}

const statsRow = document.getElementById("statsRow");
[
  ["Discharged", F.has_goal ? `${{F.progress.discharged}} / ${{F.progress.total}}` : "—"],
  ["Hard Walls", F.hard_walls.length],
  ["LFL Killed", F.recent_lfl.length],
  ["Portals", F.portals.length],
  ["KG / WS", `${{MC.kg_active}} / ${{MC.working_set_files}}`],
  ["Dreams", `${{MC.dreams_pending}} pending`],
].forEach(([k, v]) => {{
  const s = el("div", "stat");
  s.appendChild(el("div", "stat-k", k));
  s.appendChild(el("div", "stat-v", v));
  statsRow.appendChild(s);
}});

// Recent Activity Feed
const feedList = document.getElementById("feedList");
document.getElementById("feedCount").textContent = `${{ACT.length}} recent event(s)`;
if (!ACT.length) {{
  feedList.appendChild(el("div", "item-sub", "No recorded run events yet."));
}} else {{
  ACT.slice(0, 6).forEach(ev => {{
    const row = el("div", "feed-row");
    row.appendChild(el("span", `pill ${{ev.kind || "info"}}`, ev.tag));
    row.appendChild(el("span", "feed-text", ev.text));
    row.appendChild(el("span", "feed-meta", `${{ev.actor}} · ${{shortTime(ev.at).slice(11)}}`));
    feedList.appendChild(row);
  }});
}}

// Left: Open Blocker & Next Move
const nextBody = document.getElementById("nextBody");
const mcl = F.mcl_steering;
document.getElementById("mclPill").textContent = mcl && mcl.recommended_action ? `MCL: ${{mcl.recommended_action}}` : (G.terminal_outcome || "active");

if (F.open_obligations.length) {{
  const o = F.open_obligations[0];
  nextBody.appendChild(el("div", "item-title", o.title));
  nextBody.appendChild(el("div", "item-sub", `${{o.obligation_id}} (${{o.status}}) · kill: ${{trunc(o.falsification_condition, 100)}}`));
}} else if (F.has_goal) {{
  nextBody.appendChild(el("div", "item-title", "Zero open obligations remaining."));
}} else {{
  nextBody.appendChild(el("div", "item-title", "No active goal compiled for this project."));
}}

if (F.next_intervention && F.next_intervention.intervention) {{
  const sb = el("div", "sub-box");
  sb.appendChild(el("div", "stat-k", "Next Planned Intervention"));
  sb.appendChild(el("p", "item-text", trunc(F.next_intervention.intervention, 185)));
  nextBody.appendChild(sb);
}}

if (mcl && ((mcl.preferred_operators || []).length || (mcl.deprioritized_operators || []).length)) {{
  const chips = el("div", "chips");
  (mcl.preferred_operators || []).slice(0, 3).forEach(op => chips.appendChild(el("span", "pill ok", `+ ${{op}}`)));
  (mcl.deprioritized_operators || []).slice(0, 2).forEach(op => chips.appendChild(el("span", "pill err", `- ${{op}}`)));
  nextBody.appendChild(chips);
}}

// Right: Latest Verified Wins
const winsBody = document.getElementById("winsBody");
const wins = F.recent_discharged || [];
document.getElementById("winsPill").textContent = `${{F.progress.discharged}} verified`;
if (!wins.length) {{
  winsBody.appendChild(el("div", "item-sub", "No obligations discharged yet."));
}} else {{
  wins.slice(0, 4).forEach(w => {{
    const r = el("div", "win-row");
    r.appendChild(el("span", "", `✓ ${{trunc(w.title, 72)}}`));
    r.appendChild(el("span", "pill ok", `${{Number(w.confidence).toFixed(2)}}`));
    winsBody.appendChild(r);
  }});
}}
if (F.portals.length) {{
  const p = F.portals[0];
  const sb = el("div", "sub-box");
  sb.appendChild(el("div", "stat-k", "Active Cross-Domain Portal"));
  sb.appendChild(el("div", "item-sub", `${{p.domain_a}} <-> ${{p.domain_b}} (${{p.status}}, H=${{p.hardness.toFixed(2)}})`));
  winsBody.appendChild(sb);
}}

// Footer chips
const footChips = document.getElementById("footChips");
(D.ws_names || []).forEach(fn => footChips.appendChild(el("span", "pill", fn)));
if (MC.active_memories > 0) footChips.appendChild(el("span", "pill info", `${{MC.active_memories}} memories`));
if (MC.kg_active > 0) footChips.appendChild(el("span", "pill ok", `${{MC.kg_active}} KG`));
</script>
</body>
</html>
"""


def export_current_snapshot(
    store: BrainStore,
    *,
    working_set: WorkingSetManager | None = None,
    mcl: Any | None = None,
    project_id: str | None = None,
    goal_id: str | None = None,
    initial_tab: str = "frontier",
    actor: str = "",
    output_path: str | Path | None = None,
    include_html: bool = False,
) -> dict[str, Any]:
    """Generate and persist the Live Current Frontier HUD, Memory Snapshot, Takeover Card, or State Update Card."""
    mode = (initial_tab or "frontier").strip().lower()
    data = build_current_snapshot_data(
        store,
        working_set=working_set,
        mcl=mcl,
        project_id=project_id,
        goal_id=goal_id,
        require_goal=(mode not in ("memory", "takeover", "status", "update")),
    )
    if mode == "takeover":
        html = render_takeover_card_html(data, actor=actor)
        view_name = "takeover"
    elif mode in ("status", "update"):
        html = render_update_card_html(data)
        view_name = "status"
    else:
        html = render_current_snapshot_html(data, initial_tab=mode)
        view_name = "memory" if mode == "memory" else "current"

    if output_path is not None:
        out = Path(output_path).expanduser().resolve()
    else:
        slug_p = re.sub(r"[^a-zA-Z0-9_-]+", "-", data["project_id"]).strip("-") or "project"
        gid_part = f"_{data['goal_id']}" if data.get("goal_id") else ""
        out = (store.db_path.parent / "visuals" / f"{slug_p}{gid_part}_{view_name}.html").resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")

    result: dict[str, Any] = {
        "view": view_name,
        "project_id": data["project_id"],
        "goal_id": data["goal_id"],
        "goal_title": data["goal_title"],
        "goal_status": data["goal_status"],
        "html_path": str(out),
        "summary": data["summary"],
        "frontier": data["frontier"],
        "memory": data["memory"],
        "recent_activity": data.get("recent_activity") or [],
    }
    if include_html:
        result["html"] = html
    return result
