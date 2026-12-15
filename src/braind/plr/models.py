"""Strict Pydantic contracts for PLR Obligations, Branches, Witnesses, and Honest Closure."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from braind.constants import (
    BINDING_CONSTRAINT_CLASSES,
    CONFIDENCE_BASES,
    NML_SEVERITIES,
    OBLIGATION_CRITICALITIES,
    OBLIGATION_EDGE_KINDS,
    OBLIGATION_KINDS,
    PLR_OPERATORS,
    PUBLISH_CONFIDENCE_THRESHOLD,
    SB_WEIGHTS,
    VERDICTS,
    WITNESS_KINDS,
)

BANNED_PREDICATE_KEYS = frozenset({"expr", "expression", "code", "source", "python", "eval", "exec", "shell", "cmd"})


def _check_no_code_strings(obj: Any, path: str = "predicate") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in BANNED_PREDICATE_KEYS and isinstance(v, str):
                raise ValueError(
                    f"{path}.{k} holds a raw code/expression string; satisfaction predicates must be typed structures (INV-006)"
                )
            _check_no_code_strings(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _check_no_code_strings(item, f"{path}[{idx}]")


class EvidenceRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    witness_kind: str
    min_validated: int = Field(default=1, ge=1)
    min_confidence: float = Field(default=0.80, ge=0.0, le=1.0)
    require_independent_groups: int = Field(default=1, ge=1)
    freshness_max_age_seconds: int | None = Field(default=None, gt=0)

    @field_validator("witness_kind")
    @classmethod
    def _validate_witness_kind(cls, v: str) -> str:
        if v not in WITNESS_KINDS:
            raise ValueError(f"Unknown witness_kind: {v!r}")
        return v


class SatisfactionSpec(BaseModel):
    """Typed satisfaction specification (zero `eval`/raw code strings)."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["evidence", "all_of", "any_of", "negative", "registered_verifier"] = "evidence"
    evidence: EvidenceRequirement | None = None
    verifier_id: str | None = None
    predicate: dict[str, Any] = Field(default_factory=dict)
    description: str = Field(min_length=3)

    @model_validator(mode="after")
    def _validate_structure(self) -> "SatisfactionSpec":
        _check_no_code_strings(self.predicate)
        if self.mode == "evidence" and self.evidence is None:
            raise ValueError("mode='evidence' requires an EvidenceRequirement")
        if self.mode == "registered_verifier" and not (self.verifier_id or "").strip():
            raise ValueError("mode='registered_verifier' requires a non-empty verifier_id")
        return self


class ObligationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ref: str = Field(min_length=1, max_length=64)
    kind: str = "leaf"
    title: str = Field(min_length=3)
    satisfaction: SatisfactionSpec
    falsification_condition: str = Field(min_length=3)
    criticality: str = "standard"
    rationale: str = Field(default="", max_length=2000)

    @field_validator("kind")
    @classmethod
    def _v_kind(cls, v: str) -> str:
        if v not in OBLIGATION_KINDS:
            raise ValueError(f"Unknown obligation kind: {v!r}")
        return v

    @field_validator("criticality")
    @classmethod
    def _v_crit(cls, v: str) -> str:
        if v not in OBLIGATION_CRITICALITIES:
            raise ValueError(f"Unknown obligation criticality: {v!r}")
        return v


class ObligationEdgeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_ref: str = Field(min_length=1)
    to_ref: str = Field(min_length=1)
    edge_kind: str = "requires"

    @field_validator("edge_kind")
    @classmethod
    def _v_edge_kind(cls, v: str) -> str:
        if v not in OBLIGATION_EDGE_KINDS:
            raise ValueError(f"Unknown obligation edge_kind: {v!r}")
        return v

    @model_validator(mode="after")
    def _no_self_edge(self) -> "ObligationEdgeInput":
        if self.from_ref == self.to_ref:
            raise ValueError("Self-edges are forbidden in the Obligation Graph")
        return self


class NMLWallInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity: str = "hard"
    statement: str = Field(min_length=3)
    match_tokens: list[str] = Field(default_factory=list)
    provenance: str = "operator"

    @field_validator("severity")
    @classmethod
    def _v_sev(cls, v: str) -> str:
        if v not in NML_SEVERITIES:
            raise ValueError(f"Unknown NML severity: {v!r}")
        return v


class GoalCompileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1)
    thread_id: str = Field(min_length=1)
    title: str = Field(min_length=3)
    goal_text: str = Field(min_length=3)
    binding_constraint: str
    minimal_floor: str = Field(min_length=3)
    cheapest_kill_test: str = Field(min_length=3)
    publish_threshold: float = Field(default=PUBLISH_CONFIDENCE_THRESHOLD, gt=0.0, le=1.0)
    obligations: list[ObligationInput]
    edges: list[ObligationEdgeInput] = Field(default_factory=list)
    nml_walls: list[NMLWallInput] = Field(default_factory=list)
    actor: str = "agent"

    @field_validator("binding_constraint")
    @classmethod
    def _v_bc(cls, v: str) -> str:
        if v not in BINDING_CONSTRAINT_CLASSES:
            raise ValueError(f"Unknown binding_constraint: {v!r}")
        return v


class ObligationUpdateInput(BaseModel):
    """In-place update to an existing obligation during a structural goal revision."""

    model_config = ConfigDict(extra="forbid")

    obligation_id: str = Field(min_length=1)
    title: str | None = Field(default=None, min_length=3)
    falsification_condition: str | None = Field(default=None, min_length=3)
    criticality: str | None = None
    rationale: str | None = Field(default=None, max_length=2000)
    reset_if_discharged: bool = False

    @field_validator("criticality")
    @classmethod
    def _v_crit(cls, v: str | None) -> str | None:
        if v is not None and v not in OBLIGATION_CRITICALITIES:
            raise ValueError(f"Unknown obligation criticality: {v!r}")
        return v


class GoalReviseInput(BaseModel):
    """Structurally revise an active or paused goal while preserving verified progress & recording an exact diff."""

    model_config = ConfigDict(extra="forbid")

    goal_id: str = Field(min_length=1)
    reason: str = Field(default="", max_length=1000)
    title: str | None = Field(default=None, min_length=3)
    goal_text: str | None = Field(default=None, min_length=3)
    binding_constraint: str | None = None
    minimal_floor: str | None = Field(default=None, min_length=3)
    cheapest_kill_test: str | None = Field(default=None, min_length=3)
    publish_threshold: float | None = Field(default=None, gt=0.0, le=1.0)
    add_obligations: list[ObligationInput] = Field(default_factory=list)
    update_obligations: list[ObligationUpdateInput] = Field(default_factory=list)
    supersede_obligation_ids: list[str] = Field(default_factory=list)
    add_edges: list[ObligationEdgeInput] = Field(default_factory=list)
    add_nml_walls: list[NMLWallInput] = Field(default_factory=list)
    deactivate_wall_ids: list[str] = Field(default_factory=list)
    actor: str = "agent"

    @field_validator("binding_constraint")
    @classmethod
    def _v_bc(cls, v: str | None) -> str | None:
        if v is not None and v not in BINDING_CONSTRAINT_CLASSES:
            raise ValueError(f"Unknown binding_constraint: {v!r}")
        return v


class ObligationRefineInput(BaseModel):
    """Decompose an open obligation mid-flight into sharper sub-obligations."""

    model_config = ConfigDict(extra="forbid")

    goal_id: str = Field(min_length=1)
    parent_obligation_id: str = Field(min_length=1)
    obligations: list[ObligationInput] = Field(min_length=1)
    edges: list[ObligationEdgeInput] = Field(default_factory=list)
    supersede_parent: bool = False
    reason: str = Field(default="", max_length=1000)
    actor: str = "agent"


class BranchScoreComponents(BaseModel):
    model_config = ConfigDict(extra="forbid")

    coherence: float = Field(default=0.5, ge=0.0, le=1.0)
    invariant_support: float = Field(default=0.0, ge=0.0, le=1.0)
    novelty: float = Field(default=0.5, ge=0.0, le=1.0)
    explanatory_gain: float = Field(default=0.5, ge=0.0, le=1.0)
    falsifiability: float = Field(default=0.5, ge=0.0, le=1.0)
    reusability: float = Field(default=0.3, ge=0.0, le=1.0)
    convergence: float = Field(default=0.3, ge=0.0, le=1.0)
    cost: float = Field(default=0.2, ge=0.0, le=1.0)
    contradiction_risk: float = Field(default=0.1, ge=0.0, le=1.0)

    def compute_sb(self, soft_nml_penalty: float = 0.0) -> float:
        raw = (
            SB_WEIGHTS["coherence"] * self.coherence
            + SB_WEIGHTS["invariant_support"] * self.invariant_support
            + SB_WEIGHTS["novelty"] * self.novelty
            + SB_WEIGHTS["explanatory_gain"] * self.explanatory_gain
            + SB_WEIGHTS["falsifiability"] * self.falsifiability
            + SB_WEIGHTS["reusability"] * self.reusability
            + SB_WEIGHTS["convergence"] * self.convergence
            + SB_WEIGHTS["cost"] * self.cost
            + SB_WEIGHTS["contradiction_risk"] * self.contradiction_risk
        )
        return round(raw - max(0.0, soft_nml_penalty), 6)

    def dominates(self, other: "BranchScoreComponents") -> bool:
        """SPEC.md §5.1 dominance predicate."""
        return (
            self.coherence >= other.coherence
            and self.contradiction_risk <= other.contradiction_risk
            and self.cost <= other.cost
            and (
                self.invariant_support > other.invariant_support
                or self.explanatory_gain > other.explanatory_gain
            )
        )


class BranchStepInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal_id: str = Field(min_length=1)
    obligation_id: str | None = None
    parent_branch_id: str | None = None
    operator: str
    hypothesis: str = Field(min_length=3)
    rationale: str = Field(default="", max_length=2000)
    scores: BranchScoreComponents = Field(default_factory=BranchScoreComponents)
    explicit_nml_violations: list[str] = Field(default_factory=list)
    mark_dead_end: bool = False
    dead_end_reason: str | None = None
    actor: str = "agent"

    @field_validator("operator")
    @classmethod
    def _v_op(cls, v: str) -> str:
        if v not in PLR_OPERATORS:
            raise ValueError(f"Unknown PLR operator: {v!r}")
        return v


class WitnessSubmitInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal_id: str = Field(min_length=1)
    obligation_id: str = Field(min_length=1)
    branch_id: str | None = None
    witness_kind: str
    verdict: str
    confidence: float = Field(ge=0.0, le=1.0)
    confidence_basis: str
    independence_group: str = Field(min_length=1)
    source_artifact_id: str = Field(min_length=1)
    payload: dict[str, Any]
    code_fingerprint: dict[str, Any] | None = None
    actor: str = "verifier"

    @field_validator("witness_kind")
    @classmethod
    def _v_wk(cls, v: str) -> str:
        if v not in WITNESS_KINDS:
            raise ValueError(f"Unknown witness_kind: {v!r}")
        return v

    @field_validator("verdict")
    @classmethod
    def _v_verdict(cls, v: str) -> str:
        if v not in VERDICTS:
            raise ValueError(f"Unknown verdict: {v!r}")
        return v

    @field_validator("confidence_basis")
    @classmethod
    def _v_cb(cls, v: str) -> str:
        if v not in CONFIDENCE_BASES:
            raise ValueError(f"Unknown confidence_basis: {v!r}")
        return v


class InterventionProtocol(BaseModel):
    model_config = ConfigDict(extra="forbid")

    starting_condition: str
    intervention: str
    observable_result: str
    comparison_baseline: str
    failure_condition: str
    executed: bool = False


class HonestIncompleteCheckpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["honest_incomplete_checkpoint"] = "honest_incomplete_checkpoint"
    best_candidate: str | None
    current_confidence: float
    publish_threshold: float
    confidence_basis: str | None
    missing_obligations: list[dict[str, Any]]
    open_contradictions: list[str]
    next_intervention: InterventionProtocol
