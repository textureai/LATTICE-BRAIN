"""Bi-Temporal Knowledge Graph with verbatim sha256 span grounding & bounded traversal."""

from __future__ import annotations

import hashlib
import json
from collections import deque
from typing import Any

from braind.constants import KG_MAX_HOPS
from braind.db.store import BrainStore, new_id, utcnow_iso


class KGError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def _intervals_overlap(s1: str, e1: str | None, s2: str, e2: str | None) -> bool:
    """ISO-8601 UTC string interval overlap check (open-ended end = +infinity)."""
    end1 = e1 or "9999-12-31T23:59:59+00:00"
    end2 = e2 or "9999-12-31T23:59:59+00:00"
    return s1 < end2 and s2 < end1


class BiTemporalKG:
    """Evidence-grounded bi-temporal entity/relation graph in SQLite."""

    def __init__(self, store: BrainStore) -> None:
        self.store = store

    def _upsert_entity(
        self,
        conn: Any,
        *,
        project_id: str,
        canonical_name: str,
        entity_type: str,
        aliases: list[str] | None = None,
    ) -> str:
        now = utcnow_iso()
        name = canonical_name.strip()
        etype = entity_type.strip().lower()
        existing = conn.execute(
            """
            SELECT entity_id, aliases_json FROM kg_entities
            WHERE project_id = ? AND canonical_name = ? AND entity_type = ?
            """,
            (project_id, name, etype),
        ).fetchone()
        if existing is not None:
            merged = sorted(set(json.loads(existing["aliases_json"])) | set(aliases or []))
            conn.execute(
                "UPDATE kg_entities SET aliases_json = ?, updated_at = ? WHERE entity_id = ?",
                (json.dumps(merged), now, existing["entity_id"]),
            )
            return existing["entity_id"]

        eid = new_id("ent")
        conn.execute(
            """
            INSERT INTO kg_entities(entity_id, project_id, canonical_name, entity_type, aliases_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (eid, project_id, name, etype, json.dumps(sorted(set(aliases or []))), now, now),
        )
        return eid

    def upsert_fact(
        self,
        *,
        project_id: str,
        thread_id: str,
        from_entity: str,
        from_type: str,
        predicate: str,
        to_entity: str,
        to_type: str,
        source_text: str,
        source_excerpt: str,
        valid_time_start: str | None = None,
        valid_time_end: str | None = None,
        is_functional: bool = False,
        confidence: float = 0.85,
        source_memory_id: str | None = None,
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Insert a bi-temporal fact ONLY after verifying `source_excerpt` occurs verbatim in `source_text`."""
        excerpt = source_excerpt.strip()
        if not excerpt or excerpt not in source_text:
            raise KGError(
                "EVIDENCE_SPAN_MISMATCH",
                "source_excerpt must appear verbatim inside source_text; ungrounded KG triple dropped",
            )
        if from_entity.strip() == to_entity.strip() and from_type.strip().lower() == to_type.strip().lower():
            raise KGError("SELF_EDGE_FORBIDDEN", "KG self-edges are forbidden")

        now = utcnow_iso()
        v_start = valid_time_start or now
        excerpt_hash = hashlib.sha256(excerpt.encode("utf-8")).hexdigest()
        edge_id = new_id("kge")
        contradictions: list[str] = []

        with self.store.transaction() as conn:
            from_id = self._upsert_entity(conn, project_id=project_id, canonical_name=from_entity, entity_type=from_type)
            to_id = self._upsert_entity(conn, project_id=project_id, canonical_name=to_entity, entity_type=to_type)

            # Check overlapping functional predicate conflicts
            truth_status = "active"
            if is_functional:
                existing_edges = conn.execute(
                    """
                    SELECT edge_id, to_entity_id, valid_time_start, valid_time_end
                    FROM kg_edges
                    WHERE project_id = ? AND from_entity_id = ? AND predicate = ? AND truth_status = 'active'
                    """,
                    (project_id, from_id, predicate.strip()),
                ).fetchall()
                for ex in existing_edges:
                    if ex["to_entity_id"] != to_id and _intervals_overlap(
                        v_start, valid_time_end, ex["valid_time_start"], ex["valid_time_end"]
                    ):
                        contradictions.append(ex["edge_id"])

            if contradictions:
                truth_status = "contradicted"

            conn.execute(
                """
                INSERT INTO kg_edges(
                    edge_id, project_id, from_entity_id, to_entity_id,
                    predicate, is_functional, truth_status, confidence,
                    valid_time_start, valid_time_end, recorded_at,
                    source_memory_id, source_excerpt, source_text_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    edge_id,
                    project_id,
                    from_id,
                    to_id,
                    predicate.strip(),
                    1 if is_functional else 0,
                    truth_status,
                    min(1.0, max(0.0, float(confidence))),
                    v_start,
                    valid_time_end,
                    now,
                    source_memory_id,
                    excerpt,
                    excerpt_hash,
                ),
            )

            if contradictions:
                for cid in contradictions:
                    conn.execute(
                        "UPDATE kg_edges SET truth_status = 'contradicted' WHERE edge_id = ?",
                        (cid,),
                    )
                self.store.append_event(
                    conn,
                    project_id=project_id,
                    thread_id=thread_id,
                    event_type="kg_contradiction_flagged",
                    actor=actor,
                    payload={
                        "new_edge_id": edge_id,
                        "conflicting_edge_ids": contradictions,
                        "predicate": predicate.strip(),
                    },
                )
            else:
                self.store.append_event(
                    conn,
                    project_id=project_id,
                    thread_id=thread_id,
                    event_type="kg_fact_upserted",
                    actor=actor,
                    payload={"edge_id": edge_id, "predicate": predicate.strip(), "source_text_hash": excerpt_hash},
                )

        return {
            "edge_id": edge_id,
            "from_entity_id": from_id,
            "to_entity_id": to_id,
            "truth_status": truth_status,
            "source_text_hash": excerpt_hash,
            "conflicting_edge_ids": contradictions,
        }

    def query_neighborhood(
        self,
        *,
        project_id: str,
        entity_name: str,
        max_hops: int = 2,
        as_of: str | None = None,
        include_contradictions: bool = True,
    ) -> dict[str, Any]:
        """Bounded multi-hop traversal (`max_hops <= 4`, cycle-guarded) with optional `as_of` temporal slice."""
        hops = max(1, min(int(max_hops), KG_MAX_HOPS))
        with self.store.readonly() as conn:
            seeds = conn.execute(
                """
                SELECT entity_id, canonical_name, entity_type FROM kg_entities
                WHERE project_id = ? AND lower(canonical_name) = lower(?)
                """,
                (project_id, entity_name.strip()),
            ).fetchall()
            if not seeds:
                return {"entities": [], "edges": [], "as_of": as_of}

            visited_entities: dict[str, dict[str, Any]] = {s["entity_id"]: dict(s) for s in seeds}
            collected_edges: dict[str, dict[str, Any]] = {}
            q = deque([(s["entity_id"], 0) for s in seeds])

            while q:
                cur_id, depth = q.popleft()
                if depth >= hops:
                    continue
                rows = conn.execute(
                    """
                    SELECT e.*, f.canonical_name AS from_name, t.canonical_name AS to_name
                    FROM kg_edges e
                    JOIN kg_entities f ON f.entity_id = e.from_entity_id
                    JOIN kg_entities t ON t.entity_id = e.to_entity_id
                    WHERE e.project_id = ? AND (e.from_entity_id = ? OR e.to_entity_id = ?)
                    """,
                    (project_id, cur_id, cur_id),
                ).fetchall()
                for r in rows:
                    if not include_contradictions and r["truth_status"] == "contradicted":
                        continue
                    if as_of is not None:
                        if r["valid_time_start"] > as_of:
                            continue
                        if r["valid_time_end"] is not None and r["valid_time_end"] <= as_of:
                            continue
                    collected_edges[r["edge_id"]] = dict(r)
                    nxt = r["to_entity_id"] if r["from_entity_id"] == cur_id else r["from_entity_id"]
                    if nxt not in visited_entities:
                        ent_row = conn.execute(
                            "SELECT entity_id, canonical_name, entity_type FROM kg_entities WHERE entity_id = ?",
                            (nxt,),
                        ).fetchone()
                        if ent_row is not None:
                            visited_entities[nxt] = dict(ent_row)
                            q.append((nxt, depth + 1))

        return {
            "entities": list(visited_entities.values()),
            "edges": list(collected_edges.values()),
            "hops_capped": hops,
            "as_of": as_of,
        }
