"""Portal Engine: SVD fiber geometry, bipartite n_ind, H(n), 4 Coherence Tests, Transport & Staleness."""

from .engine import (
    EndpointSpec,
    PortalCheckInput,
    PortalEngine,
    PortalError,
    PortalSupportInput,
    PortalTransportInput,
    characterize_fiber_svd,
    count_independent_supports,
    portal_hardness,
    verify_incidence,
)

__all__ = [
    "EndpointSpec",
    "PortalCheckInput",
    "PortalEngine",
    "PortalError",
    "PortalSupportInput",
    "PortalTransportInput",
    "characterize_fiber_svd",
    "count_independent_supports",
    "portal_hardness",
    "verify_incidence",
]
