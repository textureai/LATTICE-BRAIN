# SPEC_IMPLEMENTATION_AUDIT — `lattice_brain_sidecar_v1`

- **Audit Date:** 2026-12-15
- **Spec:** `LATTICE-BRAIN/SPEC.md`
- **Code Root:** `LATTICE-BRAIN/src/braind/`
- **Mechanical Audit:** `SILENT_EXCEPTS = []`, `CLAIM_TRUTH_FINDINGS = []`, baseline `pytest` = `30/30 PASSED`.

---

## Requirement-by-Requirement Verification Table

| Req ID | Requirement | Status | Evidence (File / Symbol / Table / Tool) | Notes |
|---|---|---|---|---|
| `REQ-01` | Standalone product; zero `AI-LAB` runtime coupling; external/lab models via OpenAI/Anthropic API profiles only | **VERIFIED_WORKING** | `pyproject.toml`, `config.example.yaml`, `src/braind/boss/providers.py` (`OpenAICompatProvider`, `AnthropicCompatProvider`) | Zero `AI-LAB` imports anywhere in `src/braind/`. |
| `REQ-02` | Single local Python sidecar + SQLite WAL + single `constants.py` generating SQLite CHECKs | **VERIFIED_WORKING** | `src/braind/constants.py` (`CANONICAL_SQL_ENUMS`, 28 columns), `src/braind/db/schema.py` (`sql_check`, `build_ddl_statements`), `tests/test_vocabulary_sync.py` | All 28 CHECKs verified byte-for-byte against `constants.py`; SQLite rejects unlisted values. |
| `REQ-03` | Obligation Graph compiler, empty-graph rejection, cycle rejection, zero-`eval` `SatisfactionSpec`, NEGATIVE→hard NML | **VERIFIED_WORKING** | `src/braind/plr/models.py` (`SatisfactionSpec._check_no_code_strings`), `src/braind/plr/engine.py` (`PLREngine.compile_goal`, `_check_dag_acyclic`), `tests/test_plr_obligations.py` | Rejects empty graph, cycles, dangling refs, and raw code strings (`eval`/`code`/`expr`). |
| `REQ-04` | PML/NML/LFL, hard NML pre-score wall (`NO_PATH`), 20-op branching, $S_b$, dominance pruning, `bounded_strict` caps | **VERIFIED_WORKING** | `src/braind/plr/engine.py` (`PLREngine.step_branch`, `_wall_matches`), `src/braind/plr/models.py` (`BranchScoreComponents.compute_sb`, `dominates`), `tests/test_nml_and_branching.py` | Hard NML beats max $S_b$; punctuation tokens (`eval(`) matched cleanly; fork/depth/dedup enforced. |
| `REQ-05` | Monotonic Proof Ladder, tri-state verdicts, `0.50` single-sample cap, anti-vacuity, deterministic override, `0.80` Publish Gate, 4 closures, local repair | **VERIFIED_PARTIAL** | `src/braind/plr/engine.py` (`submit_witness`, `repair_obligation`, `close_goal`), `src/braind/plr/closure.py` (`evaluate_publish_gate`), `tests/test_closure_and_truth.py` | **GAP-A:** `EvidenceRequirement.freshness_max_age_seconds` is validated in schema but not yet enforced during `submit_witness` witness-age filtering. Everything else verified working. |
| `REQ-06` | Portals: pure-NumPy SVD ($\Delta, I_{RE}$), bipartite $n_{\text{ind}}$, $H(n)$, incidence check, 4 Coherence Tests, real Parity Gate, transport, staleness, contradiction | **VERIFIED_WORKING** | `src/braind/portals/engine.py` (`characterize_fiber_svd`, `count_independent_supports`, `portal_hardness`, `verify_incidence`, `PortalEngine`), `tests/test_portals.py` | Echo chamber collapses to $n_{\text{ind}}=1$; triangle extrusion→prism rejected; edited endpoint flips to `stale` and blocks transport. |
| `REQ-07` | Coherence Anchor: Boring Seed, real `parity_ok` (`Form<=Inf`), 4 tests, geodesic LFL demotion, `Form→Diag→Inv→Inf` compaction with indestructible floor | **VERIFIED_WORKING** | `src/braind/plr/coherence_anchor.py` (`select_boring_sentence_seed`, `parity_ok`, `run_coherence_anchor`, `compact_context_layers`), `tests/test_coherence_anchor.py` | Fixed AI-LAB's vacuous `parity_ok` bug and snake_case token splitting. |
| `REQ-08` | Claim-Truth AST verifier + fail-closed deterministic command runner | **VERIFIED_WORKING** | `src/braind/verifiers/claim_truth.py` (`lint_python_source`, `verify_python_code`, `run_deterministic_command`), `tests/test_closure_and_truth.py` | Dogfooded across entire `src/braind/` → 0 findings. |
| `REQ-09` | 2-Tier Scoped Memory: Working Set + §7 rules, strict scopes, bookmarks, 30d forget/restore/purge + audit, hybrid FTS5+cosine recall | **VERIFIED_WORKING** | `src/braind/memory/working_set.py`, `src/braind/memory/store.py`, `src/braind/db/vectors.py`, `tests/test_memory_scopes.py` | Missing scope IDs fail with typed errors; forget hides immediately; restore re-indexes; purge clears content and audits. |
| `REQ-10` | Bi-Temporal KG (verbatim `sha256` span check, `as_of`, functional contradictions, bounded hops) + proposal-only Idle Dreaming-Lite | **VERIFIED_WORKING** | `src/braind/memory/kg.py` (`BiTemporalKG`), `src/braind/memory/dreaming.py` (`IdleDreamingEngine`), `tests/test_kg_and_dreaming.py` | Ungrounded triple dropped with `EVIDENCE_SPAN_MISMATCH`; dreaming scan never mutates `memory_items`. |
| `REQ-11` | BOSS-Lite Controller (`WORKER→VERIFIER→CRITIC`), Task Envelope, cross-family critic, local repair, `S-Head` crisis veto, OpenAI/Anthropic HTTP adapters | **VERIFIED_PARTIAL** | `src/braind/boss/controller.py` (`BossController`), `src/braind/boss/providers.py`, `tests/test_boss_controller.py` | **GAP-B:** `BossController.run_goal` runs obligations in `created_at` order instead of topological DAG order over `obligation_edges`. **GAP-C:** `OpenAICompatProvider` and `AnthropicCompatProvider` lack mock-HTTP transport serialization tests. |
| `REQ-12` | MCP Server (`braind mcp`, 17 tools + 3 `brain://` resources) + mid-thread provider switch | **VERIFIED_WORKING** | `src/braind/mcp_server/server.py` (`create_mcp_server`), `tests/test_mcp_e2e.py` | Verified all 17 tools, `brain://goal/{id}/state` resource, and `claude_code → codex` state continuity. |
| `REQ-13` | 10-table SQLite DDL, CLI (`init/mcp/status/doctor/dream/serve-events`), HTTP/SSE telemetry, honest `CAPABILITIES.json` | **VERIFIED_WORKING** | `src/braind/cli.py`, `src/braind/observability/http_server.py`, `CAPABILITIES.json`, `tests/test_capabilities_truthfulness.py` | Phase 2 ACP and Phase 4 Electron UI honestly scored `specified (0%)`. |

---

## Audit Summary
- **Implemented & Verified Working:** `11 / 13` (`84.6%`)
- **Implemented Partial (minor/moderate hardening gaps found):** `2 / 13` (`15.4%` — `REQ-05` freshness age filter, `REQ-11` DAG topological execution order & HTTP adapter mock tests)
- **Missing (Sidecar v1 scope):** `0 / 13` (`0.0%`)
- **Explicitly Deferred Future Phases:** OpenHarness ACP JSON-RPC wrapper (Phase 2), T3 Code Electron Brain Rail UI (Phase 4).
