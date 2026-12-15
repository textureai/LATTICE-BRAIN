"""Idle Dreaming-Lite: read-only evidence scan -> proposal-only queue (NEVER auto-mutates canonical memory)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from braind.db.store import BrainStore, new_id, utcnow_iso
from braind.memory.store import MemoryStore


class IdleDreamingEngine:
    """Scans completed goals, dead-end clusters, and KG contradictions to queue reviewable proposals."""

    def __init__(self, store: BrainStore, memory_store: MemoryStore) -> None:
        self.store = store
        self.memory_store = memory_store

    def run_scan(self, *, project_id: str, thread_id: str = "dream", actor: str = "dreaming") -> dict[str, Any]:
        """Read-only snapshot scan that writes ONLY to `dream_proposals` (never `memory_items`)."""
        candidates: list[dict[str, Any]] = []

        with self.store.readonly() as conn:
            # 1. Verified closed goals -> candidate durable memory summaries
            closed_goals = conn.execute(
                """
                SELECT goal_id, title, goal_text, closure_json
                FROM goals
                WHERE project_id = ? AND terminal_outcome = 'verified_conclusion'
                """,
                (project_id,),
            ).fetchall()
            for g in closed_goals:
                fp = hashlib.sha256(f"goal_mem:{g['goal_id']}".encode("utf-8")).hexdigest()[:24]
                candidates.append(
                    {
                        "kind": "memory_candidate",
                        "title": f"Verified lesson: {g['title']}",
                        "payload": {
                            "scope": "project",
                            "project_id": project_id,
                            "item_type": "decision",
                            "content_text": f"Verified goal '{g['title']}': {g['goal_text']}",
                            "source_goal_id": g["goal_id"],
                        },
                        "evidence_refs": [g["goal_id"]],
                        "fingerprint": fp,
                    }
                )

            # 2. Contradicted KG edges -> contradiction_boundary proposals
            contradicted_edges = conn.execute(
                """
                SELECT e.edge_id, e.predicate, f.canonical_name AS from_name, t.canonical_name AS to_name, e.source_excerpt
                FROM kg_edges e
                JOIN kg_entities f ON f.entity_id = e.from_entity_id
                JOIN kg_entities t ON t.entity_id = e.to_entity_id
                WHERE e.project_id = ? AND e.truth_status = 'contradicted'
                """,
                (project_id,),
            ).fetchall()
            for ce in contradicted_edges:
                fp = hashlib.sha256(f"kg_contra:{ce['edge_id']}".encode("utf-8")).hexdigest()[:24]
                candidates.append(
                    {
                        "kind": "contradiction_boundary",
                        "title": f"Contradiction on {ce['from_name']} {ce['predicate']} {ce['to_name']}",
                        "payload": {
                            "edge_id": ce["edge_id"],
                            "statement": f"Conflicting active claim: {ce['from_name']} --{ce['predicate']}--> {ce['to_name']}",
                            "excerpt": ce["source_excerpt"],
                        },
                        "evidence_refs": [ce["edge_id"]],
                        "fingerprint": fp,
                    }
                )

            # 3. Recurring confirmed portals -> cross-session portal promotion hints
            confirmed_portals = conn.execute(
                """
                SELECT portal_id, relation_kind, n_independent, hardness, endpoint_a_json, endpoint_b_json
                FROM portals
                WHERE project_id = ? AND portal_status IN ('confirmed', 'strong')
                """,
                (project_id,),
            ).fetchall()
            for cp in confirmed_portals:
                ea = json.loads(cp["endpoint_a_json"])
                eb = json.loads(cp["endpoint_b_json"])
                fp = hashlib.sha256(f"portal_cand:{cp['portal_id']}".encode("utf-8")).hexdigest()[:24]
                candidates.append(
                    {
                        "kind": "portal_candidate",
                        "title": f"Reusable portal: {ea['name']} <-> {eb['name']}",
                        "payload": {
                            "portal_id": cp["portal_id"],
                            "relation_kind": cp["relation_kind"],
                            "n_independent": cp["n_independent"],
                            "hardness": cp["hardness"],
                        },
                        "evidence_refs": [cp["portal_id"]],
                        "fingerprint": fp,
                    }
                )

        now = utcnow_iso()
        created: list[str] = []
        skipped_existing = 0
        with self.store.transaction() as conn:
            for c in candidates:
                exists = conn.execute(
                    "SELECT proposal_id FROM dream_proposals WHERE fingerprint = ?", (c["fingerprint"],)
                ).fetchone()
                if exists is not None:
                    skipped_existing += 1
                    continue
                pid = new_id("drm")
                conn.execute(
                    """
                    INSERT INTO dream_proposals(
                        proposal_id, project_id, kind, status, title,
                        payload_json, evidence_refs_json, fingerprint, created_at
                    ) VALUES (?, ?, ?, 'pending', ?, ?, ?, ?, ?)
                    """,
                    (
                        pid,
                        project_id,
                        c["kind"],
                        c["title"],
                        json.dumps(c["payload"], sort_keys=True),
                        json.dumps(c["evidence_refs"]),
                        c["fingerprint"],
                        now,
                    ),
                )
                self.store.append_event(
                    conn,
                    project_id=project_id,
                    thread_id=thread_id,
                    event_type="dream_proposed",
                    actor=actor,
                    payload={"proposal_id": pid, "kind": c["kind"], "title": c["title"]},
                )
                created.append(pid)

        return {
            "project_id": project_id,
            "created_proposal_ids": created,
            "skipped_existing": skipped_existing,
            "memory_mutated": False,
        }

    def review_proposal(
        self,
        proposal_id: str,
        *,
        approve: bool,
        actor: str = "operator",
        thread_id: str = "dream",
    ) -> dict[str, Any]:
        """Explicit operator review of a queued proposal; ONLY approved `memory_candidate` writes memory."""
        now = utcnow_iso()
        with self.store.transaction() as conn:
            row = conn.execute("SELECT * FROM dream_proposals WHERE proposal_id = ?", (proposal_id,)).fetchone()
            if row is None:
                raise ValueError(f"Unknown proposal_id: {proposal_id}")
            if row["status"] != "pending":
                raise ValueError(f"Proposal {proposal_id} is already {row['status']!r}")
            new_status = "approved" if approve else "rejected"
            conn.execute(
                "UPDATE dream_proposals SET status = ?, reviewed_at = ? WHERE proposal_id = ?",
                (new_status, now, proposal_id),
            )
            self.store.append_event(
                conn,
                project_id=row["project_id"],
                thread_id=thread_id,
                event_type="dream_reviewed",
                actor=actor,
                payload={"proposal_id": proposal_id, "status": new_status},
            )
            payload = json.loads(row["payload_json"])
            kind = row["kind"]
            title = row["title"]

        written_memory_id: str | None = None
        if approve and kind == "memory_candidate":
            res = self.memory_store.remember(
                scope=payload["scope"],
                project_id=payload.get("project_id"),
                item_type=payload.get("item_type", "decision"),
                title=title,
                content_text=payload["content_text"],
                source_ref=f"dream:{proposal_id}",
                actor=actor,
            )
            written_memory_id = res["memory_id"]

        return {
            "proposal_id": proposal_id,
            "status": "approved" if approve else "rejected",
            "written_memory_id": written_memory_id,
        }

    def list_proposals(
        self,
        *,
        project_id: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """List Idle Dreaming proposals with decoded payload & evidence refs."""
        clauses: list[str] = []
        params: list[Any] = []
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(limit, 500)))
        sql = (
            "SELECT proposal_id, project_id, kind, status, title, payload_json, "
            "evidence_refs_json, fingerprint, created_at, reviewed_at "
            f"FROM dream_proposals {where} "
            "ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 WHEN 'rejected' THEN 2 ELSE 3 END, "
            "created_at DESC LIMIT ?"
        )
        with self.store.readonly() as conn:
            rows = conn.execute(sql, params).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            out.append(
                {
                    "proposal_id": r["proposal_id"],
                    "project_id": r["project_id"],
                    "kind": r["kind"],
                    "status": r["status"],
                    "title": r["title"],
                    "payload": json.loads(r["payload_json"]),
                    "evidence_refs": json.loads(r["evidence_refs_json"]),
                    "fingerprint": r["fingerprint"],
                    "created_at": r["created_at"],
                    "reviewed_at": r["reviewed_at"],
                }
            )
        return out

    def get_dream_board(
        self,
        *,
        project_id: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        """Return full Dreaming review board snapshot (counts by status/kind + proposals)."""
        proposals = self.list_proposals(project_id=project_id, limit=limit)
        by_status = {"pending": 0, "approved": 0, "rejected": 0, "stale": 0}
        by_kind = {"memory_candidate": 0, "contradiction_boundary": 0, "portal_candidate": 0}
        projects: set[str] = set()
        for p in proposals:
            st = p["status"]
            kd = p["kind"]
            if st in by_status:
                by_status[st] += 1
            if kd in by_kind:
                by_kind[kd] += 1
            projects.add(p["project_id"])
        return {
            "project_id": project_id,
            "projects": sorted(projects),
            "total": len(proposals),
            "by_status": by_status,
            "by_kind": by_kind,
            "proposals": proposals,
        }
