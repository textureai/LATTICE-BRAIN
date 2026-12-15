# Test Expansion Plan (Executed in Pass 2 & Pass 3)

| Test Suite | Tests | Scope Covered | Result |
|---|---:|---|---|
| `tests/test_vocabulary_sync.py` | 2 | 28 canonical SQLite CHECK constraints & rejection of unlisted enum values | PASS |
| `tests/test_plr_obligations.py` | 4 | Empty DAG rejection, raw-code rejection, cycle rejection, negative-obligation auto-NML & local repair | PASS |
| `tests/test_nml_and_branching.py` | 3 | Hard NML wall → `no_path`, dominance pruning + LFL dedup, `bounded_strict` fork/depth caps | PASS |
| `tests/test_closure_and_truth.py` | 4 | 0.50 single-sample cap, vacuous/empty rejection, deterministic override + verified closure, Claim-Truth AST & command verifier | PASS |
| `tests/test_coherence_anchor.py` | 3 | Real Parity Gate (`Form <= Inf`), Boring Sentence Seed + geodesic demotion, `Form→Diag→Inv→Inf` compaction floor | PASS |
| `tests/test_portals.py` | 3 | Golden-ratio $H(n)$ + bipartite anti-echo $n_{\text{ind}}$, triangle-extrusion vs apex construction, SVD `strong` + `get_portal` + transport + staleness + contradiction | PASS |
| `tests/test_memory_scopes.py` | 3 | Strict scope errors (no silent downgrade), Working Set Markdown + §7 rules, hybrid recall + bookmarks + 30d forget/restore/purge + `list_deletion_audit` | PASS |
| `tests/test_kg_and_dreaming.py` | 2 | Span-grounded `sha256` rejection + bi-temporal contradiction flagging, proposal-only Idle Dreaming-Lite | PASS |
| `tests/test_boss_controller.py` | 4 | Cross-family enforcement, Claim-Truth repair + LFL Task Envelope + Publish Gate, S-Head crisis veto, OpenAI & Anthropic `httpx.MockTransport` wire tests | PASS |
| `tests/test_mcp_e2e.py` | 2 | Full 17-tool MCP lifecycle with mid-thread provider switch, local HTTP/SSE telemetry & CLI | PASS |
| `tests/test_capabilities_truthfulness.py` | 1 | `CAPABILITIES.json` truthfulness gate (no stubbed/unbuilt features scored active) | PASS |
| `tests/test_adversarial_stress.py` | 7 | Branch explosion, 100% replay determinism, witness independence & freshness (`GAP-A`), scope isolation & expired restore, BOSS DAG order (`GAP-B`), 8-thread concurrent WAL writes, NaN SVD / SQLi / path traversal | PASS |
| **TOTAL** | **38** | **100% PASS (`2.33s`)** | **PASS** |
