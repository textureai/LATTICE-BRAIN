"""Coherence Anchor (Boring Seed, Real Parity Gate, 4 Frozen Tests, Geodesic Demotion) & Safe Compaction.

Fixes the AI-LAB MVP vacuity bug where `parity_ok` included candidate surface tokens
inside `allowed`, causing it to return True unconditionally.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from braind.constants import (
    CLAIM_EDGE_KINDS,
    COMPACTION_DROP_ORDER,
    EXPLANATORY_BASES,
    GROUNDING_RANK,
    GROUNDING_TIERS,
    OVERLINKING_REJECTION_THRESHOLD,
    REJECTED_EXPLANATORY_BASES,
)

_TOKEN_RE = re.compile(r"[a-z0-9]+", re.I)
_STOPWORDS = frozenset(
    {
        "the", "a", "an", "is", "are", "was", "were", "be", "to", "of", "in",
        "on", "for", "and", "or", "that", "this", "it", "as", "by", "with",
        "at", "from", "not", "no", "if", "then", "so", "we", "our", "all",
    }
)


def tokenize_structural(text: str) -> frozenset[str]:
    return frozenset(t.lower() for t in _TOKEN_RE.findall(text) if t.lower() not in _STOPWORDS)


@dataclass(frozen=True)
class AnchorClaim:
    id: str
    text: str
    grounding_tier: str
    domain: str = "general"
    constraint_tags: frozenset[str] = field(default_factory=frozenset)
    structural_tokens: frozenset[str] = field(default_factory=frozenset)
    formal_text: str = ""
    trivial: bool = False
    explanatory_basis: str = "structural"

    def __post_init__(self) -> None:
        if self.grounding_tier not in GROUNDING_TIERS:
            raise ValueError(f"Unknown grounding_tier: {self.grounding_tier!r}")
        if self.explanatory_basis not in EXPLANATORY_BASES:
            raise ValueError(f"Unknown explanatory_basis: {self.explanatory_basis!r}")


@dataclass(frozen=True)
class AnchorEdge:
    from_id: str
    to_id: str
    kind: str = "semantic"

    def __post_init__(self) -> None:
        if self.kind not in CLAIM_EDGE_KINDS:
            raise ValueError(f"Unknown claim edge kind: {self.kind!r}")


@dataclass(frozen=True)
class CoherenceCheckResult:
    ok: bool
    failed_test: str | None = None
    detail: str = ""


@dataclass(frozen=True)
class AnchorStepLog:
    iteration: int
    candidate_id: str
    accepted: bool
    reason: str


@dataclass
class CoherenceAnchorResult:
    anchor_needed: bool
    seed_id: str | None
    seed_text: str | None
    grounded_ids: list[str]
    demoted_ids: list[str]
    steps: list[AnchorStepLog]
    rejection_rate: float


def r_down(claim: AnchorClaim) -> frozenset[str]:
    """Topological reduction R_down: strip surface stopwords to bare structural essence."""
    return claim.structural_tokens | tokenize_structural(claim.text)


def structural_similarity(a: AnchorClaim, b: AnchorClaim) -> float:
    ra, rb = r_down(a), r_down(b)
    if not ra and not rb:
        return 0.0
    union = ra | rb
    return len(ra & rb) / len(union) if union else 0.0


def parity_ok(informal_text: str, formal_text: str, *, extra_grounded_tokens: frozenset[str] = frozenset()) -> bool:
    """Real Parity Gate: Info(Formal Layer) <= Info(Informal Grounded Layer).

    Rejects forward-hallucination where equations, formal symbols, or extra assertions
    smuggle in ungrounded terms absent from the informal grounded text.
    """
    if not formal_text.strip():
        return True
    grounded = tokenize_structural(informal_text) | {t.lower() for t in extra_grounded_tokens}
    formal = tokenize_structural(formal_text)
    if not formal:
        return True
    ungrounded = formal - grounded
    # Allow at most 1 connective/numeric notation token; anything beyond fails parity.
    return len(ungrounded) <= 1


def run_four_coherence_tests(
    seed: AnchorClaim,
    candidate: AnchorClaim,
    edge: AnchorEdge | None = None,
    *,
    allow_cross_domain_bridge: bool = False,
) -> CoherenceCheckResult:
    """Execute the 4 Frozen Coherence Tests (SPEC.md §5.2–§5.3). ALL 4 must pass."""
    # 1. Bidirectional
    if edge is not None and edge.kind == "one_way_analogy":
        return CoherenceCheckResult(False, "bidirectional", "one_way_analogy edge rejected")
    if not allow_cross_domain_bridge and seed.domain != candidate.domain:
        return CoherenceCheckResult(False, "bidirectional", f"domain mismatch ({seed.domain} vs {candidate.domain})")

    # 2. Constraints
    if seed.constraint_tags and candidate.constraint_tags and not (seed.constraint_tags & candidate.constraint_tags):
        return CoherenceCheckResult(False, "constraints", "governing constraint signatures are disjoint")
    if (seed.constraint_tags and not candidate.constraint_tags) or (candidate.constraint_tags and not seed.constraint_tags):
        return CoherenceCheckResult(False, "constraints", "one side omits binding constraint signatures")

    # 3. Explanatory
    if candidate.explanatory_basis in REJECTED_EXPLANATORY_BASES:
        return CoherenceCheckResult(False, "explanatory", f"unprincipled basis={candidate.explanatory_basis}")

    # 4. Novel Insight
    if candidate.trivial:
        return CoherenceCheckResult(False, "novel_insight", "trivial tautology/relabeling rejected")

    # Structural R_down overlap required unless cross-domain bridge explicitly provides structural_tokens
    if not (r_down(seed) & r_down(candidate)):
        return CoherenceCheckResult(False, "constraints", "zero structural overlap after R_down")

    return CoherenceCheckResult(True)


def select_boring_sentence_seed(claims: list[AnchorClaim]) -> AnchorClaim:
    """Rank strictly: explicit_user > observation > memory > inference; shortest minimal clause wins."""
    eligible = [c for c in claims if c.grounding_tier != "confabulation"]
    if not eligible:
        return AnchorClaim(
            id="__fallback_seed__",
            text="We are in an active session with the user.",
            grounding_tier="explicit_user",
        )
    eligible.sort(
        key=lambda c: (
            GROUNDING_RANK[c.grounding_tier],
            len(tokenize_structural(c.text)),
            len(c.text),
            c.id,
        )
    )
    return eligible[0]


def run_coherence_anchor(
    claims: list[AnchorClaim],
    edges: list[AnchorEdge],
    *,
    similarity_threshold: float = 0.15,
    max_depth: int = 8,
    max_claims: int = 128,
    force: bool = True,
    recent_rejection_rate: float = 0.0,
) -> CoherenceAnchorResult:
    """Execute Boring Sentence Seed + Geodesic Propagation + LFL Demotion."""
    if not force and recent_rejection_rate <= OVERLINKING_REJECTION_THRESHOLD:
        return CoherenceAnchorResult(
            anchor_needed=False,
            seed_id=None,
            seed_text=None,
            grounded_ids=[c.id for c in claims],
            demoted_ids=[],
            steps=[],
            rejection_rate=recent_rejection_rate,
        )

    by_id = {c.id: c for c in claims}
    seed = select_boring_sentence_seed(claims)

    # Build undirected adjacency keeping edge metadata
    adj: dict[str, list[tuple[str, AnchorEdge]]] = {c.id: [] for c in claims}
    for e in edges:
        if e.from_id in adj and e.to_id in adj:
            adj[e.from_id].append((e.to_id, e))
            adj[e.to_id].append((e.from_id, e))

    grounded: list[str] = [seed.id] if seed.id in by_id else []
    grounded_set: set[str] = set(grounded)
    steps: list[AnchorStepLog] = []
    tested: set[str] = set(grounded_set)

    q: deque[tuple[str, int]] = deque([(seed.id, 0)]) if seed.id in by_id else deque()
    iteration = 0

    while q and len(grounded) < max_claims:
        cur_id, depth = q.popleft()
        if depth >= max_depth:
            continue
        cur_claim = by_id[cur_id]
        for nxt_id, edge in adj.get(cur_id, []):
            if nxt_id in tested:
                continue
            tested.add(nxt_id)
            iteration += 1
            cand = by_id[nxt_id]

            if cand.grounding_tier == "confabulation":
                steps.append(AnchorStepLog(iteration, nxt_id, False, "confabulation_tier"))
                continue

            sim = structural_similarity(cur_claim, cand)
            if sim < similarity_threshold:
                steps.append(AnchorStepLog(iteration, nxt_id, False, f"r_down_sim={sim:.3f}<{similarity_threshold}"))
                continue

            if not parity_ok(cand.text, cand.formal_text, extra_grounded_tokens=r_down(cur_claim)):
                steps.append(AnchorStepLog(iteration, nxt_id, False, "parity_failed:Form>Inf"))
                continue

            test_res = run_four_coherence_tests(cur_claim, cand, edge)
            if not test_res.ok:
                steps.append(
                    AnchorStepLog(iteration, nxt_id, False, f"coherence_test:{test_res.failed_test}:{test_res.detail}")
                )
                continue

            grounded.append(nxt_id)
            grounded_set.add(nxt_id)
            steps.append(AnchorStepLog(iteration, nxt_id, True, f"accepted(sim={sim:.3f})"))
            q.append((nxt_id, depth + 1))

    demoted = [c.id for c in claims if c.id not in grounded_set]
    rejected_count = sum(1 for s in steps if not s.accepted)
    rej_rate = (rejected_count / len(steps)) if steps else 0.0

    return CoherenceAnchorResult(
        anchor_needed=True,
        seed_id=seed.id,
        seed_text=seed.text,
        grounded_ids=grounded,
        demoted_ids=demoted,
        steps=steps,
        rejection_rate=round(rej_rate, 4),
    )


def compact_context_layers(
    floor_text: str,
    layers: dict[str, str],
    *,
    max_chars: int,
    formalism_active: bool = False,
) -> dict[str, Any]:
    """Formalism-safe context compaction (`SPEC.md` §5.3).

    Drop order is strictly `form -> diag -> inv -> inf`.
    `floor_text` (task goal + active obligations + hard NML walls) is INDESTRUCTIBLE
    and is NEVER truncated even if `len(floor_text) > max_chars`.
    When `formalism_active=True`, `form` is protected and `diag` drops before `form`.
    """
    kept = {k: layers.get(k, "") for k in ("inf", "inv", "diag", "form") if layers.get(k)}
    dropped: list[str] = []

    drop_order = list(COMPACTION_DROP_ORDER)
    if formalism_active and "form" in drop_order:
        # Never compress mid-formalism first; defer `form` until after `diag` and `inv`.
        drop_order = ["diag", "inv", "inf", "form"]

    def _assemble(current: dict[str, str]) -> str:
        parts = [floor_text]
        for k in ("inf", "inv", "diag", "form"):
            if current.get(k):
                parts.append(f"[{k.upper()}]\n{current[k]}")
        return "\n\n".join(p for p in parts if p)

    assembled = _assemble(kept)
    for layer_name in drop_order:
        if len(assembled) <= max_chars:
            break
        if layer_name in kept:
            del kept[layer_name]
            dropped.append(layer_name)
            assembled = _assemble(kept)

    return {
        "text": assembled,
        "chars": len(assembled),
        "floor_preserved": True,
        "kept_layers": [k for k in ("inf", "inv", "diag", "form") if k in kept],
        "dropped_layers": dropped,
    }
