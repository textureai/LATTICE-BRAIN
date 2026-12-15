"""Programmatic SQLite DDL derived from `braind.constants`.

Zero hand-typed enum CHECK lists exist here: every CHECK clause is generated
from the canonical tuples in `braind.constants` so Pydantic models and SQLite
tables cannot drift.
"""

from __future__ import annotations

from braind.constants import (
    BINDING_CONSTRAINT_CLASSES,
    BOOKMARK_PRESERVATION_LEVELS,
    CONFIDENCE_BASES,
    DREAM_PROPOSAL_KINDS,
    DREAM_PROPOSAL_STATUSES,
    GOAL_STATUSES,
    KG_TRUTH_STATUSES,
    MANIFOLDS,
    MCL_ACTIONS,
    MCL_OUTCOME_LABELS,
    MEMORY_DELETION_EVENTS,
    MEMORY_ITEM_TYPES,
    MEMORY_SCOPES,
    MEMORY_STATES,
    NML_SEVERITIES,
    OBLIGATION_CRITICALITIES,
    OBLIGATION_EDGE_KINDS,
    OBLIGATION_KINDS,
    OBLIGATION_STATUSES,
    PLR_OPERATORS,
    PORTAL_DIRECTIONS,
    PORTAL_RELATION_KINDS,
    PORTAL_STATUSES,
    PROOF_STATUSES,
    RULE_ENFORCEMENTS,
    RULE_SCOPES,
    RUN_EVENT_TYPES,
    TERMINAL_OUTCOMES,
    TODO_PRIORITIES,
    TODO_STATUSES,
    VERDICTS,
    WITNESS_KINDS,
)

SCHEMA_VERSION = "1.3.0"


def sql_check(column: str, values: tuple[str, ...], *, nullable: bool = False) -> str:
    """Render an exact SQLite CHECK constraint from a canonical tuple."""
    if not values:
        raise ValueError(f"Empty vocabulary for column {column}")
    quoted = ", ".join(f"'{v.replace(chr(39), chr(39) * 2)}'" for v in values)
    if nullable:
        return f"CHECK ({column} IS NULL OR {column} IN ({quoted}))"
    return f"CHECK ({column} IN ({quoted}))"


def build_ddl_statements() -> list[str]:
    """Return ordered SQLite DDL statements for all 10 core table families."""
    return [
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL
        )
        """,
        # 1. Append-only canonical event log
        f"""
        CREATE TABLE IF NOT EXISTS run_events (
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
        """,
        "CREATE INDEX IF NOT EXISTS idx_run_events_scope ON run_events(project_id, thread_id, seq)",
        "CREATE INDEX IF NOT EXISTS idx_run_events_goal ON run_events(goal_id, seq)",
        # 2. Goals
        f"""
        CREATE TABLE IF NOT EXISTS goals (
            goal_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            thread_id TEXT NOT NULL,
            title TEXT NOT NULL,
            goal_text TEXT NOT NULL,
            binding_constraint TEXT NOT NULL {sql_check("binding_constraint", BINDING_CONSTRAINT_CLASSES)},
            minimal_floor TEXT NOT NULL,
            cheapest_kill_test TEXT NOT NULL,
            publish_threshold REAL NOT NULL DEFAULT 0.80 CHECK (publish_threshold > 0.0 AND publish_threshold <= 1.0),
            status TEXT NOT NULL DEFAULT 'active' {sql_check("status", GOAL_STATUSES)},
            terminal_outcome TEXT {sql_check("terminal_outcome", TERMINAL_OUTCOMES, nullable=True)},
            closure_json TEXT,
            revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_goals_scope ON goals(project_id, thread_id, status)",
        # 3. Obligations + Obligation DAG edges
        f"""
        CREATE TABLE IF NOT EXISTS obligations (
            obligation_id TEXT PRIMARY KEY,
            goal_id TEXT NOT NULL REFERENCES goals(goal_id) ON DELETE CASCADE,
            kind TEXT NOT NULL {sql_check("kind", OBLIGATION_KINDS)},
            title TEXT NOT NULL,
            satisfaction_spec_json TEXT NOT NULL,
            falsification_condition TEXT NOT NULL,
            criticality TEXT NOT NULL DEFAULT 'standard' {sql_check("criticality", OBLIGATION_CRITICALITIES)},
            status TEXT NOT NULL DEFAULT 'eligible' {sql_check("status", OBLIGATION_STATUSES)},
            proof_status TEXT NOT NULL DEFAULT 'unverified' {sql_check("proof_status", PROOF_STATUSES)},
            confidence REAL NOT NULL DEFAULT 0.0 CHECK (confidence >= 0.0 AND confidence <= 1.0),
            confidence_basis TEXT {sql_check("confidence_basis", CONFIDENCE_BASES, nullable=True)},
            rationale TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_obligations_goal ON obligations(goal_id, status)",
        f"""
        CREATE TABLE IF NOT EXISTS obligation_edges (
            from_id TEXT NOT NULL REFERENCES obligations(obligation_id) ON DELETE CASCADE,
            to_id TEXT NOT NULL REFERENCES obligations(obligation_id) ON DELETE CASCADE,
            edge_kind TEXT NOT NULL {sql_check("edge_kind", OBLIGATION_EDGE_KINDS)},
            PRIMARY KEY (from_id, to_id, edge_kind),
            CHECK (from_id != to_id)
        )
        """,
        # 4. Branches (PML / LFL)
        f"""
        CREATE TABLE IF NOT EXISTS branches (
            branch_id TEXT PRIMARY KEY,
            goal_id TEXT NOT NULL REFERENCES goals(goal_id) ON DELETE CASCADE,
            obligation_id TEXT REFERENCES obligations(obligation_id) ON DELETE SET NULL,
            parent_branch_id TEXT REFERENCES branches(branch_id) ON DELETE SET NULL,
            manifold TEXT NOT NULL {sql_check("manifold", MANIFOLDS)},
            operator TEXT NOT NULL {sql_check("operator", PLR_OPERATORS)},
            hypothesis TEXT NOT NULL,
            structural_signature TEXT NOT NULL,
            depth INTEGER NOT NULL DEFAULT 0 CHECK (depth >= 0),
            child_fork_count INTEGER NOT NULL DEFAULT 0 CHECK (child_fork_count >= 0),
            score_components_json TEXT NOT NULL,
            score_sb REAL NOT NULL,
            proof_status TEXT NOT NULL DEFAULT 'unverified' {sql_check("proof_status", PROOF_STATUSES)},
            dominated_by TEXT REFERENCES branches(branch_id) ON DELETE SET NULL,
            dead_end_reason TEXT,
            rationale TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_branches_goal_manifold ON branches(goal_id, manifold, score_sb DESC)",
        "CREATE INDEX IF NOT EXISTS idx_branches_sig ON branches(goal_id, structural_signature)",
        # 5. NML Walls (Hard walls are pre-filters; soft walls penalize)
        f"""
        CREATE TABLE IF NOT EXISTS nml_walls (
            wall_id TEXT PRIMARY KEY,
            goal_id TEXT REFERENCES goals(goal_id) ON DELETE CASCADE,
            project_id TEXT NOT NULL,
            severity TEXT NOT NULL {sql_check("severity", NML_SEVERITIES)},
            statement TEXT NOT NULL,
            match_tokens_json TEXT NOT NULL,
            provenance TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_nml_scope ON nml_walls(project_id, goal_id, active, severity)",
        # 6. Typed Witnesses (Non-vacuous evidence)
        f"""
        CREATE TABLE IF NOT EXISTS witnesses (
            witness_id TEXT PRIMARY KEY,
            goal_id TEXT NOT NULL REFERENCES goals(goal_id) ON DELETE CASCADE,
            obligation_id TEXT REFERENCES obligations(obligation_id) ON DELETE CASCADE,
            branch_id TEXT REFERENCES branches(branch_id) ON DELETE SET NULL,
            witness_kind TEXT NOT NULL {sql_check("witness_kind", WITNESS_KINDS)},
            verdict TEXT NOT NULL {sql_check("verdict", VERDICTS)},
            confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
            confidence_basis TEXT NOT NULL {sql_check("confidence_basis", CONFIDENCE_BASES)},
            independence_group TEXT NOT NULL,
            source_artifact_id TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL,
            code_fingerprint_json TEXT,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_witnesses_goal_obl ON witnesses(goal_id, obligation_id, verdict)",
        # 7. Portals + Bipartite Independent Supports
        f"""
        CREATE TABLE IF NOT EXISTS portals (
            portal_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            goal_id TEXT REFERENCES goals(goal_id) ON DELETE SET NULL,
            endpoint_a_json TEXT NOT NULL,
            endpoint_a_hash TEXT NOT NULL,
            endpoint_b_json TEXT NOT NULL,
            endpoint_b_hash TEXT NOT NULL,
            middle_json TEXT NOT NULL,
            relation_kind TEXT NOT NULL {sql_check("relation_kind", PORTAL_RELATION_KINDS)},
            direction TEXT NOT NULL {sql_check("direction", PORTAL_DIRECTIONS)},
            covered_element_ids_json TEXT NOT NULL,
            covered_relation_ids_json TEXT NOT NULL,
            unmatched_source_ids_json TEXT NOT NULL,
            unmatched_target_ids_json TEXT NOT NULL,
            coherence_tests_json TEXT NOT NULL,
            parity_ok INTEGER NOT NULL CHECK (parity_ok IN (0, 1)),
            incidence_ok INTEGER NOT NULL CHECK (incidence_ok IN (0, 1)),
            delta REAL NOT NULL,
            i_re REAL NOT NULL,
            n_independent INTEGER NOT NULL CHECK (n_independent >= 0),
            hardness REAL NOT NULL CHECK (hardness >= 0.0 AND hardness <= 1.0),
            portal_status TEXT NOT NULL {sql_check("portal_status", PORTAL_STATUSES)},
            stale_reason TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_portals_project_status ON portals(project_id, portal_status)",
        """
        CREATE TABLE IF NOT EXISTS portal_supports (
            support_id TEXT PRIMARY KEY,
            portal_id TEXT NOT NULL REFERENCES portals(portal_id) ON DELETE CASCADE,
            independence_group TEXT NOT NULL,
            source_artifact_id TEXT NOT NULL,
            summary TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_portal_supports_portal ON portal_supports(portal_id)",
        # 8. 2-Tier Scoped Memory + Audit Tombstones + Hybrid FTS5 & Vectors
        f"""
        CREATE TABLE IF NOT EXISTS memory_items (
            memory_id TEXT PRIMARY KEY,
            scope TEXT NOT NULL {sql_check("scope", MEMORY_SCOPES)},
            user_id TEXT,
            project_id TEXT,
            thread_id TEXT,
            item_type TEXT NOT NULL {sql_check("item_type", MEMORY_ITEM_TYPES)},
            title TEXT NOT NULL,
            content_text TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            source_ref TEXT NOT NULL,
            importance REAL NOT NULL DEFAULT 0.5 CHECK (importance >= 0.0 AND importance <= 1.0),
            is_bookmark INTEGER NOT NULL DEFAULT 0 CHECK (is_bookmark IN (0, 1)),
            preservation_level TEXT {sql_check("preservation_level", BOOKMARK_PRESERVATION_LEVELS, nullable=True)},
            state TEXT NOT NULL DEFAULT 'active' {sql_check("state", MEMORY_STATES)},
            deleted_at TEXT,
            delete_after TEXT,
            access_count INTEGER NOT NULL DEFAULT 0 CHECK (access_count >= 0),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_memory_scope_state ON memory_items(scope, state, project_id, thread_id, user_id)",
        "CREATE INDEX IF NOT EXISTS idx_memory_delete_after ON memory_items(state, delete_after)",
        f"""
        CREATE TABLE IF NOT EXISTS memory_deletions (
            event_id TEXT PRIMARY KEY,
            memory_id TEXT NOT NULL REFERENCES memory_items(memory_id) ON DELETE CASCADE,
            event_type TEXT NOT NULL {sql_check("event_type", MEMORY_DELETION_EVENTS)},
            actor TEXT NOT NULL,
            reason TEXT NOT NULL,
            scheduled_purge_at TEXT,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS memory_embeddings (
            memory_id TEXT PRIMARY KEY REFERENCES memory_items(memory_id) ON DELETE CASCADE,
            model TEXT NOT NULL,
            dim INTEGER NOT NULL CHECK (dim > 0),
            vector_blob BLOB NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
            memory_id UNINDEXED,
            title,
            content_text,
            tokenize='porter unicode61'
        )
        """,
        # 9. Bi-Temporal Knowledge Graph (verbatim sha256 spans)
        """
        CREATE TABLE IF NOT EXISTS kg_entities (
            entity_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            canonical_name TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            aliases_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(project_id, canonical_name, entity_type)
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS kg_edges (
            edge_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            from_entity_id TEXT NOT NULL REFERENCES kg_entities(entity_id) ON DELETE CASCADE,
            to_entity_id TEXT NOT NULL REFERENCES kg_entities(entity_id) ON DELETE CASCADE,
            predicate TEXT NOT NULL,
            is_functional INTEGER NOT NULL DEFAULT 0 CHECK (is_functional IN (0, 1)),
            truth_status TEXT NOT NULL DEFAULT 'active' {sql_check("truth_status", KG_TRUTH_STATUSES)},
            confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
            valid_time_start TEXT NOT NULL,
            valid_time_end TEXT,
            recorded_at TEXT NOT NULL,
            superseded_by_edge_id TEXT REFERENCES kg_edges(edge_id) ON DELETE SET NULL,
            source_memory_id TEXT REFERENCES memory_items(memory_id) ON DELETE SET NULL,
            source_excerpt TEXT NOT NULL,
            source_text_hash TEXT NOT NULL,
            CHECK (from_entity_id != to_entity_id)
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_kg_edges_project_pred ON kg_edges(project_id, from_entity_id, predicate, truth_status)",
        # 10. Idle Dreaming-Lite (proposal-only queue)
        f"""
        CREATE TABLE IF NOT EXISTS dream_proposals (
            proposal_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            kind TEXT NOT NULL {sql_check("kind", DREAM_PROPOSAL_KINDS)},
            status TEXT NOT NULL DEFAULT 'pending' {sql_check("status", DREAM_PROPOSAL_STATUSES)},
            title TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            evidence_refs_json TEXT NOT NULL,
            fingerprint TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            reviewed_at TEXT
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_dream_project_status ON dream_proposals(project_id, status)",
        # 11. MCL-Lite Meta-Control Telemetry & Policy Lattice (v1.2.0)
        f"""
        CREATE TABLE IF NOT EXISTS mcl_telemetry (
            decision_id TEXT PRIMARY KEY,
            goal_id TEXT NOT NULL REFERENCES goals(goal_id) ON DELETE CASCADE,
            branch_id TEXT REFERENCES branches(branch_id) ON DELETE SET NULL,
            state_signature TEXT NOT NULL,
            chosen_action TEXT NOT NULL {sql_check("chosen_action", MCL_ACTIONS)},
            completeness_before REAL NOT NULL CHECK (completeness_before >= 0.0 AND completeness_before <= 1.0),
            completeness_after REAL NOT NULL CHECK (completeness_after >= 0.0 AND completeness_after <= 1.0),
            completeness_delta REAL NOT NULL,
            contradiction_before INTEGER NOT NULL CHECK (contradiction_before >= 0),
            contradiction_after INTEGER NOT NULL CHECK (contradiction_after >= 0),
            contradiction_delta INTEGER NOT NULL,
            branch_stopped_after INTEGER NOT NULL DEFAULT 0 CHECK (branch_stopped_after IN (0, 1)),
            promotion_succeeded INTEGER NOT NULL DEFAULT 0 CHECK (promotion_succeeded IN (0, 1)),
            checkpoint_created INTEGER NOT NULL DEFAULT 0 CHECK (checkpoint_created IN (0, 1)),
            replay_verified_after INTEGER NOT NULL DEFAULT 0 CHECK (replay_verified_after IN (0, 1)),
            outcome_label TEXT NOT NULL DEFAULT 'neutral' {sql_check("outcome_label", MCL_OUTCOME_LABELS)},
            metadata_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_mcl_sig_action ON mcl_telemetry(state_signature, chosen_action, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_mcl_goal ON mcl_telemetry(goal_id, created_at)",
        # 12. Shared Project To-Do List (user & agent manageable backlog)
        f"""
        CREATE TABLE IF NOT EXISTS project_todos (
            todo_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            goal_id TEXT REFERENCES goals(goal_id) ON DELETE SET NULL,
            title TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open' {sql_check("status", TODO_STATUSES)},
            priority TEXT NOT NULL DEFAULT 'normal' {sql_check("priority", TODO_PRIORITIES)},
            added_by TEXT NOT NULL DEFAULT 'user',
            tags_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_project_todos_scope ON project_todos(project_id, status, priority, created_at)",
        # 13. Master Agent Rules (standing directives injected into every goal's Hard Floor)
        f"""
        CREATE TABLE IF NOT EXISTS master_rules (
            rule_id TEXT PRIMARY KEY,
            scope TEXT NOT NULL DEFAULT 'global' {sql_check("scope", RULE_SCOPES)},
            project_id TEXT,
            statement TEXT NOT NULL,
            enforcement TEXT NOT NULL DEFAULT 'must' {sql_check("enforcement", RULE_ENFORCEMENTS)},
            category TEXT NOT NULL DEFAULT 'general',
            added_by TEXT NOT NULL DEFAULT 'user',
            active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_master_rules_scope ON master_rules(active, scope, project_id, created_at)",
    ]
