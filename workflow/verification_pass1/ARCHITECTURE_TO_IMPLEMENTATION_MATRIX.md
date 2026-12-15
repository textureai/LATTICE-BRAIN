# Architecture-to-Implementation Matrix — LATTICE-BRAIN (`braind`)

| Spec / Plan Subsystem | Source File(s) | SQLite Table(s) | Test Coverage | Status |
|---|---|---|---|---|
| Canonical Vocabulary & CHECK Derivation | `src/braind/constants.py`, `src/braind/db/schema.py` | All 16 tables (28 CHECK columns) | `tests/test_vocabulary_sync.py` | VERIFIED |
| Config & Runtime Composition | `src/braind/config.py`, `src/braind/runtime.py` | `schema_migrations`, `run_events` | `tests/test_mcp_e2e.py`, CLI smoke | VERIFIED |
| SQLite WAL Store & Hybrid Vectors | `src/braind/db/store.py`, `src/braind/db/vectors.py` | `memory_items_fts`, `memory_vectors`, `run_events` | `tests/test_memory_scopes.py`, `tests/test_adversarial_stress.py` | VERIFIED |
| PLR Obligation Compiler & DAG | `src/braind/plr/models.py`, `src/braind/plr/engine.py` | `goals`, `obligations`, `obligation_edges` | `tests/test_plr_obligations.py` | VERIFIED |
| Hard NML, 20-Op $S_b$, Dominance, LFL | `src/braind/plr/engine.py` | `nml_walls`, `branches`, `lfl_dead_ends` | `tests/test_nml_and_branching.py`, `tests/test_adversarial_stress.py` | VERIFIED |
| Proof Ladder, Freshness, 0.50 Cap, Publish Gate | `src/braind/plr/engine.py`, `src/braind/plr/closure.py` | `witnesses`, `obligations`, `goals` | `tests/test_closure_and_truth.py`, `tests/test_adversarial_stress.py` | VERIFIED (`GAP-A` fixed) |
| Coherence Anchor & Formalism Compaction | `src/braind/plr/coherence_anchor.py` | `run_events` | `tests/test_coherence_anchor.py` | VERIFIED |
| Claim-Truth AST & Deterministic Verifiers | `src/braind/verifiers/claim_truth.py` | `witnesses` (via PLR/BOSS) | `tests/test_closure_and_truth.py`, self-dogfood sweep | VERIFIED |
| Portals (SVD, Bipartite $n_{\text{ind}}$, $H(n)$, Transport) | `src/braind/portals/engine.py` | `portals`, `portal_supports` | `tests/test_portals.py`, `tests/test_adversarial_stress.py` | VERIFIED (`GAP-D` fixed) |
| Working Set Markdown & Scoped Memory | `src/braind/memory/working_set.py`, `src/braind/memory/store.py` | `memory_items`, `memory_items_fts`, `memory_vectors`, `memory_deletions` | `tests/test_memory_scopes.py`, `tests/test_adversarial_stress.py` | VERIFIED (`GAP-D` fixed) |
| Bi-Temporal Span-Grounded KG & Dreaming-Lite | `src/braind/memory/kg.py`, `src/braind/memory/dreaming.py` | `kg_edges`, `dream_proposals` | `tests/test_kg_and_dreaming.py` | VERIFIED |
| BOSS-Lite Controller & Provider Adapters | `src/braind/boss/controller.py`, `src/braind/boss/providers.py` | `goals`, `obligations`, `witnesses`, `run_events` | `tests/test_boss_controller.py`, `tests/test_adversarial_stress.py` | VERIFIED (`GAP-B`, `GAP-C` fixed) |
| MCP Sidecar Server (17 tools, 3 resources) | `src/braind/mcp_server/server.py` | All runtime tables | `tests/test_mcp_e2e.py` | VERIFIED |
| Local Telemetry HTTP/SSE & CLI | `src/braind/observability/http_server.py`, `src/braind/cli.py` | `schema_migrations`, `run_events`, summary counts | `tests/test_mcp_e2e.py`, CLI runner verification | VERIFIED (`GAP-D` fixed) |
| Capabilities Truthfulness Registry | `CAPABILITIES.json` | — | `tests/test_capabilities_truthfulness.py` | VERIFIED |
