"""Tier-2 Scoped Memory Store: strict scope validation, bookmarks, 30d forget/restore/purge & hybrid search."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from braind.constants import (
    BOOKMARK_PRESERVATION_LEVELS,
    FORGET_TTL_DAYS,
    MEMORY_ITEM_TYPES,
    MEMORY_SCOPES,
)
from braind.db.store import BrainStore, new_id, utcnow_iso
from braind.db.vectors import Embedder, cosine_top_k, vector_to_blob

_FTS_SAFE_RE = re.compile(r"[a-zA-Z0-9_]+")


class MemoryError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def _validate_scope_ids(
    scope: str,
    *,
    user_id: str | None,
    project_id: str | None,
    thread_id: str | None,
) -> tuple[str | None, str | None, str | None]:
    """Strict scope membership validation — NEVER silently downgrades missing IDs to `global`."""
    if scope not in MEMORY_SCOPES:
        raise MemoryError("INVALID_SCOPE", f"Unknown memory scope: {scope!r}")
    if scope == "global":
        return None, None, None
    if scope == "user":
        if not (user_id or "").strip():
            raise MemoryError("USER_ID_REQUIRED", "scope='user' requires non-empty user_id")
        return user_id.strip(), None, None
    if scope == "project":
        if not (project_id or "").strip():
            raise MemoryError("PROJECT_REQUIRED", "scope='project' requires non-empty project_id")
        return None, project_id.strip(), None
    # scope == "thread"
    if not (thread_id or "").strip():
        raise MemoryError("THREAD_REQUIRED", "scope='thread' requires non-empty thread_id")
    return None, (project_id.strip() if project_id else None), thread_id.strip()


def _build_fts_query(raw: str) -> str:
    tokens = _FTS_SAFE_RE.findall(raw)
    if not tokens:
        return ""
    return " OR ".join(f'"{t}"' for t in tokens[:16])


class MemoryStore:
    """Canonical scoped memory writer, hybrid FTS5+cosine retriever, and 30-day tombstone manager."""

    def __init__(self, store: BrainStore, embedder: Embedder | None = None) -> None:
        self.store = store
        self.embedder = embedder or Embedder()

    def remember(
        self,
        *,
        scope: str,
        title: str,
        content_text: str,
        item_type: str = "fact",
        user_id: str | None = None,
        project_id: str | None = None,
        thread_id: str | None = None,
        source_ref: str = "agent",
        importance: float = 0.5,
        is_bookmark: bool = False,
        preservation_level: str | None = None,
        actor: str = "agent",
    ) -> dict[str, Any]:
        if item_type not in MEMORY_ITEM_TYPES:
            raise MemoryError("INVALID_ITEM_TYPE", f"Unknown item_type: {item_type!r}")
        if not title.strip() or not content_text.strip():
            raise MemoryError("EMPTY_MEMORY_CONTENT", "title and content_text must be non-empty")
        if is_bookmark:
            preservation_level = preservation_level or "MAXIMUM"
            importance = max(importance, 0.95)
        if preservation_level is not None and preservation_level not in BOOKMARK_PRESERVATION_LEVELS:
            raise MemoryError("INVALID_PRESERVATION_LEVEL", f"Unknown preservation_level: {preservation_level!r}")

        uid, pid, tid = _validate_scope_ids(scope, user_id=user_id, project_id=project_id, thread_id=thread_id)
        now = utcnow_iso()
        memory_id = new_id("mem")
        sha = hashlib.sha256(content_text.encode("utf-8")).hexdigest()
        vec = self.embedder.embed(f"{title}\n{content_text}")

        with self.store.transaction() as conn:
            conn.execute(
                """
                INSERT INTO memory_items(
                    memory_id, scope, user_id, project_id, thread_id,
                    item_type, title, content_text, content_sha256, source_ref,
                    importance, is_bookmark, preservation_level, state,
                    access_count, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', 0, ?, ?)
                """,
                (
                    memory_id,
                    scope,
                    uid,
                    pid,
                    tid,
                    item_type,
                    title.strip(),
                    content_text,
                    sha,
                    source_ref,
                    min(1.0, max(0.0, float(importance))),
                    1 if is_bookmark else 0,
                    preservation_level,
                    now,
                    now,
                ),
            )
            conn.execute(
                "INSERT INTO memory_fts(memory_id, title, content_text) VALUES (?, ?, ?)",
                (memory_id, title.strip(), content_text),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO memory_embeddings(memory_id, model, dim, vector_blob, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (memory_id, self.embedder.model_id, int(vec.shape[0]), vector_to_blob(vec), now),
            )
            self.store.append_event(
                conn,
                project_id=pid or "global",
                thread_id=tid or "global",
                event_type="memory_written",
                actor=actor,
                payload={"memory_id": memory_id, "scope": scope, "item_type": item_type, "is_bookmark": is_bookmark},
            )

        return {
            "memory_id": memory_id,
            "scope": scope,
            "item_type": item_type,
            "title": title.strip(),
            "content_sha256": sha,
            "is_bookmark": is_bookmark,
            "preservation_level": preservation_level,
        }

    def forget(
        self,
        memory_id: str,
        *,
        reason: str = "user_requested",
        actor: str = "operator",
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        """Soft-delete with 30-day tombstone; immediately removes from FTS5 & vector retrieval."""
        now_obj = now_dt or datetime.now(timezone.utc)
        now_iso = now_obj.isoformat()
        purge_iso = (now_obj + timedelta(days=FORGET_TTL_DAYS)).isoformat()

        with self.store.transaction() as conn:
            row = conn.execute("SELECT * FROM memory_items WHERE memory_id = ?", (memory_id,)).fetchone()
            if row is None:
                raise MemoryError("MEMORY_NOT_FOUND", f"Unknown memory_id: {memory_id}")
            if row["state"] == "purged":
                raise MemoryError("ALREADY_PURGED", f"Memory {memory_id} is permanently purged")

            cur = conn.execute(
                """
                UPDATE memory_items
                SET state = 'deleted_pending', deleted_at = ?, delete_after = ?, updated_at = ?
                WHERE memory_id = ? AND state = 'active'
                """,
                (now_iso, purge_iso, now_iso, memory_id),
            )
            if cur.rowcount == 0:
                raise MemoryError("ALREADY_FORGOTTEN", f"Memory {memory_id} is already pending deletion")

            conn.execute("DELETE FROM memory_fts WHERE memory_id = ?", (memory_id,))
            conn.execute("DELETE FROM memory_embeddings WHERE memory_id = ?", (memory_id,))
            conn.execute(
                """
                INSERT INTO memory_deletions(
                    event_id, memory_id, event_type, actor, reason, scheduled_purge_at, created_at
                ) VALUES (?, ?, 'forget', ?, ?, ?, ?)
                """,
                (new_id("mdel"), memory_id, actor, reason, purge_iso, now_iso),
            )
            self.store.append_event(
                conn,
                project_id=row["project_id"] or "global",
                thread_id=row["thread_id"] or "global",
                event_type="memory_forgotten",
                actor=actor,
                payload={"memory_id": memory_id, "delete_after": purge_iso, "reason": reason},
            )

        return {"memory_id": memory_id, "state": "deleted_pending", "delete_after": purge_iso}

    def restore(
        self,
        memory_id: str,
        *,
        reason: str = "user_undo",
        actor: str = "operator",
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        """Restore a pending-deleted memory within its 30-day window and re-index FTS5 + vectors."""
        now_obj = now_dt or datetime.now(timezone.utc)
        now_iso = now_obj.isoformat()

        with self.store.transaction() as conn:
            row = conn.execute("SELECT * FROM memory_items WHERE memory_id = ?", (memory_id,)).fetchone()
            if row is None:
                raise MemoryError("MEMORY_NOT_FOUND", f"Unknown memory_id: {memory_id}")
            if row["state"] != "deleted_pending":
                raise MemoryError("NOT_RESTORABLE", f"Memory {memory_id} has state={row['state']!r}")
            if row["delete_after"] and datetime.fromisoformat(row["delete_after"]) < now_obj:
                raise MemoryError("RESTORE_WINDOW_EXPIRED", f"30-day restore window expired at {row['delete_after']}")

            cur = conn.execute(
                """
                UPDATE memory_items
                SET state = 'active', deleted_at = NULL, delete_after = NULL, updated_at = ?
                WHERE memory_id = ? AND state = 'deleted_pending'
                """,
                (now_iso, memory_id),
            )
            if cur.rowcount == 0:
                raise MemoryError("RESTORE_CONFLICT", f"Failed to restore {memory_id}")

            vec = self.embedder.embed(f"{row['title']}\n{row['content_text']}")
            conn.execute(
                "INSERT INTO memory_fts(memory_id, title, content_text) VALUES (?, ?, ?)",
                (memory_id, row["title"], row["content_text"]),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO memory_embeddings(memory_id, model, dim, vector_blob, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (memory_id, self.embedder.model_id, int(vec.shape[0]), vector_to_blob(vec), now_iso),
            )
            conn.execute(
                """
                INSERT INTO memory_deletions(
                    event_id, memory_id, event_type, actor, reason, scheduled_purge_at, created_at
                ) VALUES (?, ?, 'restore', ?, ?, NULL, ?)
                """,
                (new_id("mdel"), memory_id, actor, reason, now_iso),
            )
            self.store.append_event(
                conn,
                project_id=row["project_id"] or "global",
                thread_id=row["thread_id"] or "global",
                event_type="memory_restored",
                actor=actor,
                payload={"memory_id": memory_id, "reason": reason},
            )

        return {"memory_id": memory_id, "state": "active"}

    def purge_expired(self, *, now_dt: datetime | None = None, actor: str = "system") -> dict[str, Any]:
        """Permanently purge tombstones whose 30-day TTL has expired."""
        now_obj = now_dt or datetime.now(timezone.utc)
        now_iso = now_obj.isoformat()
        purged_ids: list[str] = []

        with self.store.transaction() as conn:
            expired = conn.execute(
                """
                SELECT memory_id, project_id, thread_id FROM memory_items
                WHERE state = 'deleted_pending' AND delete_after <= ?
                """,
                (now_iso,),
            ).fetchall()
            for r in expired:
                mid = r["memory_id"]
                conn.execute(
                    """
                    UPDATE memory_items
                    SET state = 'purged', content_text = '[PURGED]', updated_at = ?
                    WHERE memory_id = ? AND state = 'deleted_pending'
                    """,
                    (now_iso, mid),
                )
                conn.execute("DELETE FROM memory_fts WHERE memory_id = ?", (mid,))
                conn.execute("DELETE FROM memory_embeddings WHERE memory_id = ?", (mid,))
                conn.execute(
                    """
                    INSERT INTO memory_deletions(
                        event_id, memory_id, event_type, actor, reason, scheduled_purge_at, created_at
                    ) VALUES (?, ?, 'purge', ?, 'ttl_expired', NULL, ?)
                    """,
                    (new_id("mdel"), mid, actor, now_iso),
                )
                self.store.append_event(
                    conn,
                    project_id=r["project_id"] or "global",
                    thread_id=r["thread_id"] or "global",
                    event_type="memory_purged",
                    actor=actor,
                    payload={"memory_id": mid},
                )
                purged_ids.append(mid)

        return {"purged_count": len(purged_ids), "purged_ids": purged_ids}

    def recall(
        self,
        *,
        query: str,
        include_scopes: list[str] | None = None,
        user_id: str | None = None,
        project_id: str | None = None,
        thread_id: str | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        """Hybrid scoped recall (FTS5 BM25 + cosine vector union), strictly excluding deleted/purged items."""
        scopes = include_scopes or ["thread", "project", "user", "global"]
        for s in scopes:
            if s not in MEMORY_SCOPES:
                raise MemoryError("INVALID_SCOPE", f"Unknown scope in include_scopes: {s!r}")

        scope_clauses: list[str] = []
        params: list[Any] = []
        if "global" in scopes:
            scope_clauses.append("(m.scope = 'global')")
        if "user" in scopes and user_id:
            scope_clauses.append("(m.scope = 'user' AND m.user_id = ?)")
            params.append(user_id)
        if "project" in scopes and project_id:
            scope_clauses.append("(m.scope = 'project' AND m.project_id = ?)")
            params.append(project_id)
        if "thread" in scopes and thread_id:
            scope_clauses.append("(m.scope = 'thread' AND m.thread_id = ?)")
            params.append(thread_id)

        if not scope_clauses:
            return {"items": [], "scope_mix": {}, "query": query}

        where_scope = " OR ".join(scope_clauses)
        fts_q = _build_fts_query(query)
        q_vec = self.embedder.embed(query) if query.strip() else None

        scores: dict[str, float] = {}
        rows_by_id: dict[str, dict[str, Any]] = {}

        with self.store.readonly() as conn:
            # 1. Load active candidate pool in authorized scopes
            active_rows = conn.execute(
                f"""
                SELECT m.*, e.vector_blob
                FROM memory_items m
                LEFT JOIN memory_embeddings e ON e.memory_id = m.memory_id
                WHERE m.state = 'active' AND ({where_scope})
                """,
                params,
            ).fetchall()
            allowed_ids = {r["memory_id"] for r in active_rows}
            for r in active_rows:
                d = dict(r)
                d.pop("vector_blob", None)
                rows_by_id[r["memory_id"]] = d

            # 2. FTS5 BM25 leg
            if fts_q and allowed_ids:
                fts_rows = conn.execute(
                    "SELECT memory_id, bm25(memory_fts) AS rank FROM memory_fts WHERE memory_fts MATCH ? LIMIT ?",
                    (fts_q, max(limit * 3, 20)),
                ).fetchall()
                for fr in fts_rows:
                    mid = fr["memory_id"]
                    if mid in allowed_ids:
                        # SQLite bm25() is lower-is-better (negative); convert to positive boost
                        boost = 1.0 / (1.0 + max(0.0, float(fr["rank"]) + 5.0))
                        scores[mid] = scores.get(mid, 0.0) + 0.65 * boost

            # 3. Cosine vector leg
            if q_vec is not None and allowed_ids:
                vec_cands = [(r["memory_id"], r["vector_blob"]) for r in active_rows if r["vector_blob"]]
                for mid, sim in cosine_top_k(q_vec, vec_cands, top_k=max(limit * 3, 20), min_score=0.05):
                    scores[mid] = scores.get(mid, 0.0) + 0.55 * sim

            # 4. Bookmarks & importance tie-break (never leak non-matching junk when query is non-empty,
            #    but if query is empty return highest-importance active items & bookmarks)
            if not query.strip():
                for mid, item in rows_by_id.items():
                    scores[mid] = float(item["importance"]) + (0.5 if item["is_bookmark"] else 0.0)
            else:
                for mid in list(scores.keys()):
                    item = rows_by_id[mid]
                    scores[mid] += 0.15 * float(item["importance"]) + (0.20 if item["is_bookmark"] else 0.0)

        ranked_ids = sorted(scores.keys(), key=lambda mid: (-scores[mid], mid))[:limit]
        results = []
        scope_mix: dict[str, int] = {}
        for mid in ranked_ids:
            item = rows_by_id[mid]
            item["score"] = round(scores[mid], 6)
            results.append(item)
            scope_mix[item["scope"]] = scope_mix.get(item["scope"], 0) + 1

        if ranked_ids:
            with self.store.transaction() as conn:
                conn.executemany(
                    "UPDATE memory_items SET access_count = access_count + 1 WHERE memory_id = ?",
                    [(mid,) for mid in ranked_ids],
                )

        return {"items": results, "scope_mix": scope_mix, "query": query}

    def list_deletion_audit(self, *, memory_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        """Read durable forget/restore/purge audit trail from `memory_deletions`."""
        with self.store.readonly() as conn:
            if memory_id is not None:
                rows = conn.execute(
                    "SELECT * FROM memory_deletions WHERE memory_id = ? ORDER BY created_at ASC LIMIT ?",
                    (memory_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM memory_deletions ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def reindex_embeddings(self, *, project_id: str | None = None) -> dict[str, Any]:
        """Re-compute and persist `memory_embeddings` for all active memories using the current Embedder."""
        now = utcnow_iso()
        with self.store.readonly() as conn:
            if project_id:
                rows = conn.execute(
                    """
                    SELECT memory_id, title, content_text
                    FROM memory_items
                    WHERE state = 'active' AND project_id = ?
                    """,
                    (project_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT memory_id, title, content_text FROM memory_items WHERE state = 'active'"
                ).fetchall()

        updates: list[tuple[str, str, int, bytes, str]] = []
        for r in rows:
            vec = self.embedder.embed(f"{r['title']}\n{r['content_text']}")
            updates.append(
                (r["memory_id"], self.embedder.model_id, int(vec.shape[0]), vector_to_blob(vec), now)
            )

        with self.store.transaction() as conn:
            conn.executemany(
                """
                INSERT INTO memory_embeddings(memory_id, model, dim, vector_blob, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(memory_id) DO UPDATE SET
                    model = excluded.model,
                    dim = excluded.dim,
                    vector_blob = excluded.vector_blob,
                    updated_at = excluded.updated_at
                """,
                updates,
            )

        return {
            "project_id": project_id,
            "reindexed_count": len(updates),
            "model_id": self.embedder.model_id,
            "diagnostics": self.embedder.diagnostics(),
        }
