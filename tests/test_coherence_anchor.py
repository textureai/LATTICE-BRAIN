"""Coherence Anchor, fixed real Parity Gate & Formalism-Safe Compaction tests."""

from __future__ import annotations

from braind.plr.coherence_anchor import (
    AnchorClaim,
    AnchorEdge,
    compact_context_layers,
    parity_ok,
    run_coherence_anchor,
)


def test_real_parity_gate_catches_forward_hallucination():
    assert parity_ok("Cache latency grew when workers saturated the pool", "cache latency pool workers") is True
    assert (
        parity_ok(
            "Cache latency grew under load",
            "Hilbert_space_manifold_eigenvalue_tensor_bundle_cohomology_operator",
        )
        is False
    )


def test_coherence_anchor_seed_rank_and_geodesic_demotion():
    claims = [
        AnchorClaim(
            id="c_user",
            text="Test failed on line 12 in parser",
            grounding_tier="explicit_user",
            domain="code",
            constraint_tags=frozenset({"deterministic"}),
        ),
        AnchorClaim(
            id="c_good",
            text="Parser line 12 failed because null input raises TypeError",
            grounding_tier="observation",
            domain="code",
            constraint_tags=frozenset({"deterministic"}),
            explanatory_basis="structural",
        ),
        AnchorClaim(
            id="c_one_way",
            text="Parser line 12 reminds me of quantum tunneling",
            grounding_tier="inference",
            domain="physics",
            constraint_tags=frozenset({"quantum"}),
            explanatory_basis="surface",
        ),
        AnchorClaim(
            id="c_hallucinated_formal",
            text="Parser line 12 failed",
            formal_text="Riemannian_Ricci_curvature_tensor_alpha_beta_gamma_delta",
            grounding_tier="inference",
            domain="code",
            constraint_tags=frozenset({"deterministic"}),
            explanatory_basis="structural",
        ),
    ]
    edges = [
        AnchorEdge("c_user", "c_good", kind="logical"),
        AnchorEdge("c_user", "c_one_way", kind="one_way_analogy"),
        AnchorEdge("c_user", "c_hallucinated_formal", kind="logical"),
    ]
    res = run_coherence_anchor(claims, edges, force=True)
    assert res.seed_id == "c_user"
    assert res.grounded_ids == ["c_user", "c_good"]
    assert set(res.demoted_ids) == {"c_one_way", "c_hallucinated_formal"}


def test_compaction_truncation_order_and_indestructible_floor():
    floor = "GOAL + HARD NML WALLS: NEVER DROP PRODUCTION DB"
    layers = {
        "inf": "Informal grounded notes " * 10,
        "inv": "Invariants and dead ends " * 10,
        "diag": "Diagram and portal summary " * 10,
        "form": "Formal equation derivation " * 10,
    }
    res = compact_context_layers(floor, layers, max_chars=400, formalism_active=False)
    assert floor in res["text"]
    assert res["dropped_layers"][0] == "form"
    assert res["dropped_layers"][1] == "diag"

    # Even with tiny max_chars, floor is NEVER truncated
    tiny = compact_context_layers(floor, layers, max_chars=10, formalism_active=False)
    assert tiny["text"] == floor
    assert tiny["dropped_layers"] == ["form", "diag", "inv", "inf"]

    # When formalism_active=True, diag drops BEFORE form
    mid_form = compact_context_layers(floor, layers, max_chars=750, formalism_active=True)
    assert mid_form["dropped_layers"][0] == "diag"
