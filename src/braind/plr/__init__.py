"""PLR cognitive core: Obligations, Three-Manifold Workspace, Branching, Closure & Coherence Anchor."""

from .closure import evaluate_publish_gate
from .coherence_anchor import (
    AnchorClaim,
    AnchorEdge,
    CoherenceAnchorResult,
    compact_context_layers,
    parity_ok,
    run_coherence_anchor,
)
from .engine import PLREngine, PLRError
from .models import (
    BranchScoreComponents,
    BranchStepInput,
    EvidenceRequirement,
    GoalCompileInput,
    HonestIncompleteCheckpoint,
    InterventionProtocol,
    NMLWallInput,
    ObligationEdgeInput,
    ObligationInput,
    SatisfactionSpec,
    WitnessSubmitInput,
)

__all__ = [
    "AnchorClaim",
    "AnchorEdge",
    "BranchScoreComponents",
    "BranchStepInput",
    "CoherenceAnchorResult",
    "EvidenceRequirement",
    "GoalCompileInput",
    "HonestIncompleteCheckpoint",
    "InterventionProtocol",
    "NMLWallInput",
    "ObligationEdgeInput",
    "ObligationInput",
    "PLREngine",
    "PLRError",
    "SatisfactionSpec",
    "WitnessSubmitInput",
    "compact_context_layers",
    "evaluate_publish_gate",
    "parity_ok",
    "run_coherence_anchor",
]
