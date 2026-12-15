"""SQLite WAL connection manager, atomic transactions, and append-only `run_events`."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from braind.constants import RUN_EVENT_TYPES
from braind.db.schema import SCHEMA_VERSION, build_ddl_statements, sql_check


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class BrainStore:
    """Single-file SQLite WAL store backing all `braind` subsystems."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path).expanduser().resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    @contextmanager
    def readonly(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.transaction() as conn:
            for stmt in build_ddl_statements():
                conn.execute(stmt)
            # Idempotent v1.1.0 migration: add `rationale` column to existing DBs
            for table in ("obligations", "branches"):
                cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
                if "rationale" not in cols:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN rationale TEXT NOT NULL DEFAULT ''")
            # Idempotent v1.3.0 migration: add `code_fingerprint_json` to `witnesses`
            wit_cols = {r["name"] for r in conn.execute("PRAGMA table_info(witnesses)").fetchall()}
            if "code_fingerprint_json" not in wit_cols:
                conn.execute("ALTER TABLE witnesses ADD COLUMN code_fingerprint_json TEXT")
            # Idempotent v1.2.0/v1.3.0 migration: upgrade `run_events` CHECK constraint to include all canonical event types
            # while preserving every existing row and exact `seq` autoincrement value.
            re_sql_row = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'run_events'"
            ).fetchone()
            if re_sql_row and any(ev not in str(re_sql_row["sql"]) for ev in RUN_EVENT_TYPES):
                conn.execute(
                    f"""
                    CREATE TABLE run_events__migrated (
                        seq INTEGER PRIMARY KEY AUTOINCREMENT,
                        event_id TEXT NOT NULL UNIQUE,
                        project_id TEXT NOT NULL,
                        thread_id TEXT NOT NULL,
                        goal_id TEXT,
                        event_type TEXT NOT NULL {sql_check("event_type", RUN_EVENT_TYPES)},
                        actor TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    INSERT INTO run_events__migrated(
                        seq, event_id, project_id, thread_id, goal_id,
                        event_type, actor, payload_json, created_at
                    )
                    SELECT seq, event_id, project_id, thread_id, goal_id,
                           event_type, actor, payload_json, created_at
                    FROM run_events
                    ORDER BY seq ASC
                    """
                )
                conn.execute("DROP TABLE run_events")
                conn.execute("ALTER TABLE run_events__migrated RENAME TO run_events")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_run_events_scope ON run_events(project_id, thread_id, seq)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_run_events_goal ON run_events(goal_id, seq)")
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (SCHEMA_VERSION, utcnow_iso()),
            )

    def append_event(
        self,
        conn: sqlite3.Connection,
        *,
        project_id: str,
        thread_id: str,
        event_type: str,
        actor: str,
        payload: dict[str, Any],
        goal_id: str | None = None,
    ) -> str:
        if event_type not in RUN_EVENT_TYPES:
            raise ValueError(f"Unknown run event_type: {event_type!r}")
        event_id = new_id("evt")
        conn.execute(
            """
            INSERT INTO run_events(
                event_id, project_id, thread_id, goal_id,
                event_type, actor, payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                project_id,
                thread_id,
                goal_id,
                event_type,
                actor,
                json.dumps(payload, sort_keys=True),
                utcnow_iso(),
            ),
        )
        return event_id

    def list_events(
        self,
        *,
        project_id: str | None = None,
        thread_id: str | None = None,
        goal_id: str | None = None,
        after_seq: int = 0,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses = ["seq > ?"]
        params: list[Any] = [after_seq]
        if project_id is not None:
            clauses.append("project_id = ?")
            params.append(project_id)
        if thread_id is not None:
            clauses.append("thread_id = ?")
            params.append(thread_id)
        if goal_id is not None:
            clauses.append("goal_id = ?")
            params.append(goal_id)
        params.append(max(1, min(limit, 500)))
        sql = (
            "SELECT seq, event_id, project_id, thread_id, goal_id, event_type, actor, payload_json, created_at "
            f"FROM run_events WHERE {' AND '.join(clauses)} ORDER BY seq ASC LIMIT ?"
        )
        with self.readonly() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            {
                "seq": r["seq"],
                "event_id": r["event_id"],
                "project_id": r["project_id"],
                "thread_id": r["thread_id"],
                "goal_id": r["goal_id"],
                "event_type": r["event_type"],
                "actor": r["actor"],
                "payload": json.loads(r["payload_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def summary_counts(self) -> dict[str, Any]:
        """Return live operator telemetry counts across all core tables."""
        with self.readonly() as conn:
            goals = {
                r["status"]: r["c"]
                for r in conn.execute("SELECT status, COUNT(*) AS c FROM goals GROUP BY status")
            }
            obligations = {
                r["status"]: r["c"]
                for r in conn.execute("SELECT status, COUNT(*) AS c FROM obligations GROUP BY status")
            }
            branches = {
                r["manifold"]: r["c"]
                for r in conn.execute("SELECT manifold, COUNT(*) AS c FROM branches GROUP BY manifold")
            }
            nml = {
                r["severity"]: r["c"]
                for r in conn.execute("SELECT severity, COUNT(*) AS c FROM nml_walls WHERE active = 1 GROUP BY severity")
            }
            portals = {
                r["portal_status"]: r["c"]
                for r in conn.execute("SELECT portal_status, COUNT(*) AS c FROM portals GROUP BY portal_status")
            }
            memories = {
                r["state"]: r["c"]
                for r in conn.execute("SELECT state, COUNT(*) AS c FROM memory_items GROUP BY state")
            }
            dreams = {
                r["status"]: r["c"]
                for r in conn.execute("SELECT status, COUNT(*) AS c FROM dream_proposals GROUP BY status")
            }
            kg_edges = {
                r["truth_status"]: r["c"]
                for r in conn.execute("SELECT truth_status, COUNT(*) AS c FROM kg_edges GROUP BY truth_status")
            }
            mcl_decisions = {
                r["outcome_label"]: r["c"]
                for r in conn.execute("SELECT outcome_label, COUNT(*) AS c FROM mcl_telemetry GROUP BY outcome_label")
            }
            events_total = conn.execute("SELECT COUNT(*) AS c FROM run_events").fetchone()["c"]
        return {
            "schema_version": SCHEMA_VERSION,
            "db_path": str(self.db_path),
            "goals": goals,
            "obligations": obligations,
            "branches": branches,
            "active_nml_walls": nml,
            "portals": portals,
            "memory_items": memories,
            "kg_edges": kg_edges,
            "dream_proposals": dreams,
            "mcl_decisions": mcl_decisions,
            "run_events_total": events_total,
        }
