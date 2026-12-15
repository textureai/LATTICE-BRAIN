"""Single source of truth for all LATTICE-BRAIN vocabularies, weights, and gates.

Every Pydantic Literal validator and every SQLite CHECK constraint in `db/schema.py`
is mechanically derived from these tuples and locked by `tests/test_vocabulary_sync.py`.
"""

from __future__ import annotations

import math

# ---------------------------------------------------------------------------
# Epistemic thresholds & safeguard caps
# ---------------------------------------------------------------------------

PHI: float = (1.0 + math.sqrt(5.0)) / 2.0

SINGLE_SAMPLE_CONFIDENCE_CAP: float = 0.50
PUBLISH_CONFIDENCE_THRESHOLD: float = 0.80

MAX_BRANCH_DEPTH: int = 6
MAX_CHILD_FORKS: int = 2
MAX_ACTIVE_BRANCHES_PER_GOAL: int = 64

OVERLINKING_REJECTION_THRESHOLD: float = 0.50
MODE_OSCILLATION_CRISIS_THRESHOLD: float = 0.40
COHERENCE_CRISIS_FLOOR: float = 0.35

PORTAL_HARDNESS_MIN_N: int = 3
PORTAL_MIN_I_RE_PROVISIONAL: float = 0.05
PORTAL_MIN_I_RE_STRONG: float = 0.20
PORTAL_MIN_N_CONFIRMED: int = 5
PORTAL_MIN_N_STRONG: int = 8
PORTAL_MIN_HARDNESS_STRONG: float = 0.90

FORGET_TTL_DAYS: int = 30
KG_MAX_HOPS: int = 4

# Master Branch Score S_b weights (SPEC.md §5.1)
SB_WEIGHTS: dict[str, float] = {
    "coherence": 1.0,
    "invariant_support": 0.8,
    "novelty": 0.6,
    "explanatory_gain": 0.8,
    "falsifiability": 0.5,
    "reusability": 0.5,
    "convergence": 0.4,
    "cost": -0.4,
    "contradiction_risk": -1.0,
}

# ---------------------------------------------------------------------------
# PLR & Obligation Graph vocabularies
# ---------------------------------------------------------------------------

BINDING_CONSTRAINT_CLASSES: tuple[str, ...] = (
    "physical_math",
    "missing_knowledge",
    "engineering_representation",
    "coordination_incentive",
    "inherited_habit",
)

GOAL_STATUSES: tuple[str, ...] = (
    "active",
    "closed",
    "paused",
)

TERMINAL_OUTCOMES: tuple[str, ...] = (
    "verified_conclusion",
    "derived_contradiction",
    "no_path",
    "honest_incomplete_checkpoint",
)

OBLIGATION_KINDS: tuple[str, ...] = (
    "root",
    "and",
    "or",
    "ordered",
    "conditional",
    "invariant",
    "negative",
    "maintenance",
    "leaf",
)

OBLIGATION_STATUSES: tuple[str, ...] = (
    "declared",
    "eligible",
    "resolving",
    "blocked",
    "candidate_satisfied",
    "discharged",
    "contradicted",
    "superseded",
    "waived",
)

OBLIGATION_EDGE_KINDS: tuple[str, ...] = (
    "requires",
    "alternative",
    "precedes",
    "activates_true",
    "activates_false",
    "maintains",
    "constrains",
    "derived_from",
    "refines",
)

OBLIGATION_CRITICALITIES: tuple[str, ...] = (
    "advisory",
    "standard",
    "critical",
)

PROOF_STATUSES: tuple[str, ...] = (
    "unverified",
    "partial",
    "structurally_valid",
    "constraint_valid",
    "witness_supported",
    "verified",
    "replay_verified",
    "contradicted",
    "failed",
)

PROOF_STATUS_RANK: dict[str, float] = {
    "unverified": 0.0,
    "partial": 0.3,
    "structurally_valid": 0.4,
    "constraint_valid": 0.5,
    "witness_supported": 0.7,
    "verified": 0.9,
    "replay_verified": 1.0,
    "contradicted": 0.0,
    "failed": 0.0,
}

POSITIVE_PROOF_LADDER: tuple[str, ...] = (
    "unverified",
    "partial",
    "structurally_valid",
    "constraint_valid",
    "witness_supported",
    "verified",
    "replay_verified",
)

MANIFOLDS: tuple[str, ...] = (
    "pml",
    "nml",
    "lfl",
)

NML_SEVERITIES: tuple[str, ...] = (
    "hard",
    "soft",
)

VERDICTS: tuple[str, ...] = (
    "verified",
    "falsified",
    "unverifiable",
)

CONFIDENCE_BASES: tuple[str, ...] = (
    "deterministic_compute",
    "formal_closure",
    "self_consistency",
    "single_sample",
)

PLR_OPERATORS: tuple[str, ...] = (
    "FORWARD",
    "INVERSE",
    "COMPOSITION",
    "CONTRAPOSITIVE",
    "CONSTRAINT",
    "LIMIT",
    "BIFURCATION",
    "NORMALIZATION",
    "DIMENSIONAL_REDUCTION",
    "INVARIANT",
    "SYMMETRY",
    "DUALITY",
    "ANALOGY",
    "LOOP_CLOSURE",
    "FIXED_POINT",
    "CONTRACTION",
    "EXHAUSTION",
    "DIAGONALIZATION",
    "GENERATING_FUNCTION",
    "RECURSIVE_DECOMPOSITION",
    "COMPUTE",
)

WITNESS_KINDS: tuple[str, ...] = (
    "support",
    "contradiction",
    "constraint",
    "invariant",
    "equivalence",
    "normalization",
    "symmetry",
    "limit",
    "duality",
    "fixed_point",
    "convergence",
    "bifurcation",
    "analogy",
    "contrapositive",
    "exhaustion",
    "diagonalization",
    "generator",
    "recursion",
    "composition",
    "reconstruction",
    "counterexample",
    "admissibility",
    "replay",
    "promotion",
    "deterministic_test",
    "claim_truth_lint",
    "critic_review",
)

# ---------------------------------------------------------------------------
# Portals & Coherence Anchor vocabularies
# ---------------------------------------------------------------------------

PORTAL_RELATION_KINDS: tuple[str, ...] = (
    "equivalence",
    "isomorphism",
    "embedding",
    "projection",
    "construction",
    "functional_correspondence",
    "shared_model",
)

PORTAL_DIRECTIONS: tuple[str, ...] = (
    "a_to_b",
    "b_to_a",
    "bidirectional",
)

PORTAL_STATUSES: tuple[str, ...] = (
    "rejected",
    "provisional",
    "confirmed",
    "strong",
    "stale",
    "contradicted",
    "deprecated",
    "merged",
)

PORTAL_ASSERTION_ORIGINS: tuple[str, ...] = (
    "observation",
    "formal_input",
    "derived_with_evidence",
    "unverified_hypothesis",
)

GROUNDING_TIERS: tuple[str, ...] = (
    "explicit_user",
    "observation",
    "memory",
    "inference",
    "confabulation",
)

GROUNDING_RANK: dict[str, int] = {
    "explicit_user": 0,
    "observation": 1,
    "memory": 2,
    "inference": 3,
    "confabulation": 4,
}

EXPLANATORY_BASES: tuple[str, ...] = (
    "structural",
    "functional",
    "physical_constraint",
    "coincidence",
    "linguistic_accident",
    "surface",
)

REJECTED_EXPLANATORY_BASES: frozenset[str] = frozenset(
    {"coincidence", "linguistic_accident", "surface"}
)

CLAIM_EDGE_KINDS: tuple[str, ...] = (
    "semantic",
    "logical",
    "one_way_analogy",
)

# Compaction truncation order (drop first -> drop last; goal + hard NML are floor)
COMPACTION_DROP_ORDER: tuple[str, ...] = (
    "form",
    "diag",
    "inv",
    "inf",
)

# ---------------------------------------------------------------------------
# Memory, KG & Dreaming vocabularies
# ---------------------------------------------------------------------------

MEMORY_SCOPES: tuple[str, ...] = (
    "global",
    "user",
    "project",
    "thread",
)

MEMORY_ITEM_TYPES: tuple[str, ...] = (
    "fact",
    "preference",
    "config",
    "policy",
    "decision",
    "artifact",
    "summary",
    "dead_end",
    "evaluation",
    "bookmark",
)

MEMORY_STATES: tuple[str, ...] = (
    "active",
    "deleted_pending",
    "purged",
)

MEMORY_DELETION_EVENTS: tuple[str, ...] = (
    "forget",
    "restore",
    "purge",
)

BOOKMARK_PRESERVATION_LEVELS: tuple[str, ...] = (
    "MAXIMUM",
    "HIGH",
)

WORKING_SET_FILES: tuple[str, ...] = (
    "MEMORY.md",
    "DECISIONS.md",
    "DEAD_ENDS.md",
    "OPEN_LOOPS.md",
)

# §7 natural-use memory application rules (exact forbidden meta-phrases)
MEMORY_FORBIDDEN_PHRASES: tuple[str, ...] = (
    "Based on your memories",
    "According to my memories",
    "I recall",
    "I remember",
    "From memory",
    "In my memory",
    "I see that",
    "I notice",
    "Your data shows",
    "Your profile indicates",
)

KG_TRUTH_STATUSES: tuple[str, ...] = (
    "active",
    "superseded",
    "contradicted",
)

DREAM_PROPOSAL_KINDS: tuple[str, ...] = (
    "memory_candidate",
    "contradiction_boundary",
    "portal_candidate",
)

DREAM_PROPOSAL_STATUSES: tuple[str, ...] = (
    "pending",
    "approved",
    "rejected",
    "stale",
)

# ---------------------------------------------------------------------------
# BOSS-Lite & Run Events vocabularies
# ---------------------------------------------------------------------------

BOSS_ROLES: tuple[str, ...] = (
    "planner",
    "worker",
    "verifier",
    "critic",
    "triage",
)

RUN_EVENT_TYPES: tuple[str, ...] = (
    "goal_compiled",
    "nml_added",
    "branch_created",
    "branch_rejected_nml",
    "branch_pruned_dominated",
    "branch_demoted_lfl",
    "witness_submitted",
    "deterministic_override",
    "obligation_discharged",
    "obligation_contradicted",
    "obligation_repaired",
    "goal_closed",
    "coherence_anchor_reset",
    "portal_checked",
    "portal_transported",
    "portal_stale",
    "portal_contradicted",
    "memory_written",
    "memory_forgotten",
    "memory_restored",
    "memory_purged",
    "working_set_updated",
    "kg_fact_upserted",
    "kg_contradiction_flagged",
    "dream_proposed",
    "dream_reviewed",
    "boss_role_dispatched",
    "boss_crisis_veto",
    "verifier_verdict",
    "mcl_decision_recorded",
    "mcl_reflection_steered",
    "witness_stale_code_changed",
    "diff_checked",
    "bundle_exported",
    "bundle_imported",
)

# ---------------------------------------------------------------------------
# MCL-Lite (Meta-Control Layer & Policy Lattice) vocabularies
# ---------------------------------------------------------------------------

MCL_MIN_SAMPLE: int = 8
MCL_COLD_START_PRIOR: str = "continue_expand"

MCL_ACTIONS: tuple[str, ...] = (
    "continue_expand",
    "stop",
    "pivot_counterexample",
    "retrieve_more_memory",
    "promote",
    "checkpoint",
    "fork",
    "merge",
    "defer",
)

MCL_OUTCOME_LABELS: tuple[str, ...] = (
    "success",
    "neutral",
    "failure",
)

TODO_STATUSES: tuple[str, ...] = (
    "open",
    "in_progress",
    "done",
    "cancelled",
)

TODO_PRIORITIES: tuple[str, ...] = (
    "low",
    "normal",
    "high",
    "urgent",
)

RULE_SCOPES: tuple[str, ...] = (
    "global",
    "project",
)

RULE_ENFORCEMENTS: tuple[str, ...] = (
    "must",
    "prefer",
    "avoid",
)

# Registry used by schema generator and conformance tests
CANONICAL_SQL_ENUMS: dict[str, tuple[str, ...]] = {
    "goals.binding_constraint": BINDING_CONSTRAINT_CLASSES,
    "goals.status": GOAL_STATUSES,
    "goals.terminal_outcome": TERMINAL_OUTCOMES,
    "obligations.kind": OBLIGATION_KINDS,
    "obligations.criticality": OBLIGATION_CRITICALITIES,
    "obligations.status": OBLIGATION_STATUSES,
    "obligations.proof_status": PROOF_STATUSES,
    "obligations.confidence_basis": CONFIDENCE_BASES,
    "obligation_edges.edge_kind": OBLIGATION_EDGE_KINDS,
    "branches.manifold": MANIFOLDS,
    "branches.operator": PLR_OPERATORS,
    "branches.proof_status": PROOF_STATUSES,
    "nml_walls.severity": NML_SEVERITIES,
    "witnesses.witness_kind": WITNESS_KINDS,
    "witnesses.verdict": VERDICTS,
    "witnesses.confidence_basis": CONFIDENCE_BASES,
    "portals.relation_kind": PORTAL_RELATION_KINDS,
    "portals.direction": PORTAL_DIRECTIONS,
    "portals.portal_status": PORTAL_STATUSES,
    "memory_items.scope": MEMORY_SCOPES,
    "memory_items.item_type": MEMORY_ITEM_TYPES,
    "memory_items.state": MEMORY_STATES,
    "memory_items.preservation_level": BOOKMARK_PRESERVATION_LEVELS,
    "memory_deletions.event_type": MEMORY_DELETION_EVENTS,
    "kg_edges.truth_status": KG_TRUTH_STATUSES,
    "dream_proposals.kind": DREAM_PROPOSAL_KINDS,
    "dream_proposals.status": DREAM_PROPOSAL_STATUSES,
    "run_events.event_type": RUN_EVENT_TYPES,
    "mcl_telemetry.chosen_action": MCL_ACTIONS,
    "mcl_telemetry.outcome_label": MCL_OUTCOME_LABELS,
    "project_todos.status": TODO_STATUSES,
    "project_todos.priority": TODO_PRIORITIES,
    "master_rules.scope": RULE_SCOPES,
    "master_rules.enforcement": RULE_ENFORCEMENTS,
}
