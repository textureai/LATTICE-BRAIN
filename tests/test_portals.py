"""Portal Engine positive & negative-control tests (echo chamber, extrusion prism, staleness, SVD)."""

from __future__ import annotations

import math

from braind.portals.engine import (
    EndpointSpec,
    PortalCheckInput,
    PortalSupportInput,
    PortalTransportInput,
    StructuredRelation,
    characterize_fiber_svd,
    count_independent_supports,
    portal_hardness,
)
from braind.runtime import BrainRuntime


def _supports(n: int) -> list[PortalSupportInput]:
    return [
        PortalSupportInput(
            independence_group=f"grp_{i}",
            source_artifact_id=f"src_{i}",
            summary=f"Independent verification {i}",
        )
        for i in range(n)
    ]


def test_golden_ratio_hardness_and_bipartite_anti_echo_chamber():
    assert portal_hardness(0) == 0.0
    assert portal_hardness(2) == 0.0
    phi = (1 + math.sqrt(5)) / 2
    assert abs(portal_hardness(3) - (1.0 - phi ** -1)) < 1e-5
    assert portal_hardness(8) >= 0.94

    # 5 paraphrases tracing to ONE shared source artifact collapse to n_ind = 1
    echo = [
        PortalSupportInput(independence_group=f"paraphrase_{i}", source_artifact_id="paper_1", summary=f"Restatement {i}")
        for i in range(5)
    ]
    assert count_independent_supports(echo) == 1

    # Chained transitive group/artifact overlap also collapses to 1 component
    chained = [
        PortalSupportInput(independence_group="g1", source_artifact_id="a1", summary="src_1"),
        PortalSupportInput(independence_group="g1", source_artifact_id="a2", summary="src_2"),
        PortalSupportInput(independence_group="g2", source_artifact_id="a2", summary="src_3"),
    ]
    assert count_independent_supports(chained) == 1
    assert count_independent_supports(_supports(6)) == 6


def test_canonical_negative_example_triangle_extrusion_vs_apex_construction(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")

    triangle = EndpointSpec(
        name="triangle",
        domain="2d_geometry",
        elements=["v1", "v2", "v3"],
        constraint_tags=["simplex", "convex_polytope"],
        scope="planar_2d",
        incidence={"vertices": 3, "edges": 3, "faces": 1},
    )
    tetrahedron = EndpointSpec(
        name="tetrahedron",
        domain="3d_geometry",
        elements=["t1", "t2", "t3", "t4"],
        constraint_tags=["simplex", "convex_polytope"],
        scope="euclidean_3d",
        incidence={"vertices": 4, "edges": 6, "faces": 4},
    )

    # NEGATIVE CONTROL: Extruding a triangle yields a triangular prism (6V, 9E, 5F) != tetrahedron (4V, 6E, 4F)
    bad = rt.portals.check_and_record(
        PortalCheckInput(
            project_id="geom",
            thread_id="t1",
            endpoint_a=triangle,
            endpoint_b=tetrahedron,
            relation_kind="construction",
            direction="a_to_b",
            element_map={"v1": "t1", "v2": "t2", "v3": "t3"},
            constructed_incidence={"vertices": 6, "edges": 9, "faces": 5},
            explanatory_basis="structural",
            novel_prediction="Extrusion yields 4-vertex simplex",
            supports=_supports(6),
        )
    )
    assert bad["portal_status"] == "rejected"
    assert bad["incidence_ok"] is False

    # POSITIVE: Apex construction matches tetrahedron incidence (4V, 6E, 4F) -> CONFIRMED construction (not isomorphism!)
    good = rt.portals.check_and_record(
        PortalCheckInput(
            project_id="geom",
            thread_id="t1",
            endpoint_a=triangle,
            endpoint_b=tetrahedron,
            relation_kind="construction",
            direction="a_to_b",
            shared_middle={"operation": "add_apex_point"},
            element_map={"v1": "t1", "v2": "t2", "v3": "t3"},
            constructed_incidence={"vertices": 4, "edges": 6, "faces": 4},
            explanatory_basis="structural",
            novel_prediction="Adding one apex point connects to all 3 base vertices forming 3 new triangular faces",
            supports=_supports(6),
        )
    )
    assert good["portal_status"] == "confirmed"
    assert good["incidence_ok"] is True

    # Cannot silently invert `construction` (a_to_b) to `b_to_a`
    inv_try = rt.portals.transport_claim(
        PortalTransportInput(
            portal_id=good["portal_id"],
            claim_id="c1",
            claim_statement="Reverse simplex claim",
            required_element_ids=["v1"],
            requested_direction="b_to_a",
        )
    )
    assert inv_try["eligible"] is False
    assert inv_try["code"] in ("DIRECTION_NOT_SUPPORTED", "NON_INVERTIBLE_RELATION_KIND")


def test_portal_svd_strong_tier_transport_staleness_and_contradiction(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")

    ep_a = EndpointSpec(
        name="queue_backpressure",
        domain="distributed_systems",
        elements=["producer", "buffer", "consumer"],
        relations=[StructuredRelation(id="r_flow", kind="feeds", source="producer", target="buffer")],
        constraint_tags=["conservation", "bounded_capacity"],
        scope="message_queues",
    )
    ep_b = EndpointSpec(
        name="hydraulic_reservoir",
        domain="fluid_mechanics",
        elements=["inflow", "tank", "outflow"],
        relations=[StructuredRelation(id="h_flow", kind="feeds", source="inflow", target="tank")],
        constraint_tags=["conservation", "bounded_capacity"],
        scope="laminar_flow",
    )

    # Tight linear fiber in 3D space (high explained variance ratio along principal axis, tight radial spread)
    fiber = [[float(i), 2.0 * i + 0.01, -0.5 * i] for i in range(1, 9)]
    geom = characterize_fiber_svd(fiber, endpoint_rank_max=1)
    assert geom["delta"] >= 0.0
    assert geom["i_re"] >= 0.20

    res = rt.portals.check_and_record(
        PortalCheckInput(
            project_id="sys",
            thread_id="t1",
            endpoint_a=ep_a,
            endpoint_b=ep_b,
            relation_kind="equivalence",
            direction="bidirectional",
            shared_middle={"law": "rate_in - rate_out = d(storage)/dt"},
            element_map={"producer": "inflow", "buffer": "tank", "consumer": "outflow"},
            relation_map={"r_flow": "h_flow"},
            explanatory_basis="physical_constraint",
            novel_prediction="Oscillatory backpressure occurs when feedback delay exceeds buffer drain constant",
            supports=_supports(8),
            fiber_embeddings=fiber,
            endpoint_rank_max=1,
        )
    )
    assert res["portal_status"] == "strong"
    assert res["n_independent"] == 8

    # Verify get_portal reads persisted portal_supports rows cleanly
    full_portal = rt.portals.get_portal(res["portal_id"])
    assert len(full_portal["supports"]) == 8

    # Covered claim transport succeeds as candidate_evidence_only
    tr = rt.portals.transport_claim(
        PortalTransportInput(
            portal_id=res["portal_id"],
            claim_id="clm_1",
            claim_statement="Damping inflow prevents overflow",
            required_element_ids=["producer", "buffer"],
            required_relation_ids=["r_flow"],
            requested_direction="a_to_b",
            current_endpoint_a=ep_a,
            current_endpoint_b=ep_b,
        )
    )
    assert tr["eligible"] is True
    assert tr["authority"] == "candidate_evidence_only"
    assert tr["target_revalidation_required"] is True

    # Uncovered dependency is rejected
    tr_missing = rt.portals.transport_claim(
        PortalTransportInput(
            portal_id=res["portal_id"],
            claim_id="clm_2",
            claim_statement="Needs unmapped relation",
            required_relation_ids=["r_unmapped"],
            requested_direction="a_to_b",
        )
    )
    assert tr_missing["eligible"] is False
    assert tr_missing["code"] == "UNCOVERED_CLAIM_DEPENDENCIES"

    # Editing endpoint_a flips portal immediately to `stale` and blocks transport
    edited_a = ep_a.model_copy(update={"scope": "unbounded_queues"})
    tr_stale = rt.portals.transport_claim(
        PortalTransportInput(
            portal_id=res["portal_id"],
            claim_id="clm_1",
            claim_statement="Damping inflow prevents overflow",
            required_element_ids=["producer"],
            requested_direction="a_to_b",
            current_endpoint_a=edited_a,
        )
    )
    assert tr_stale["eligible"] is False
    assert tr_stale["code"] == "PORTAL_STALE"

    # Contradiction demotion severs portal permanently
    dem = rt.portals.demote_contradicted(res["portal_id"], reason="empirical_counterexample")
    assert dem["portal_status"] == "contradicted"
