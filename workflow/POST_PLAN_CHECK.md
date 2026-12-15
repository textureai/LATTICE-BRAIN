# POST_PLAN_CHECK — QA Validation & Spec Compliance Gate

- **Feature:** `lattice_brain_sidecar_v1`
- **Spec Audited:** `LATTICE-BRAIN/SPEC.md`
- **Plan Audited:** `LATTICE-BRAIN/workflow/PLAN.md`
- **Audit Date:** 2026-12-15

---

# 1. Spec Decomposition (Requirement Index)

| Req ID | Spec Section | Requirement Summary |
|---|---|---|
| `REQ-01` | §1–§2 | Standalone two-process architecture; zero runtime dependency on `AI-LAB` services/DBs; external/lab endpoints via standard OpenAI/Anthropic API profiles only. |
| `REQ-02` | §2 | Single local Python sidecar (`braind`), single SQLite DB (`WAL`), single canonical `constants.py` generating Pydantic types + SQLite `CHECK`s. |
| `REQ-03` | §3 #1, §5.1 | Constrain-first Obligation Graph compiler (`AND/OR/ORDERED/CONDITIONAL/INVARIANT/NEGATIVE/MAINTENANCE`), non-empty graph gate, typed zero-`eval` `SatisfactionSpec`. |
| `REQ-04` | §3 #2, §5.1 | Three-Manifold Workspace (`PML/NML/LFL`); hard NML is a pre-score wall (`NO_PATH` if zero survive); dead ends retained in LFL; 20-operator tags; $S_b$ scoring; dominance pruning; `bounded_strict` caps. |
| `REQ-05` | §3 #3–#5, #7–#8 | Monotonic Proof Ladder; tri-state verdicts (`verified\|falsified\|unverifiable`); `0.50` single-sample cap; anti-vacuity; no worker self-certification; deterministic-overrides-intuition; `0.80` Publish Gate; 4 Honest Closure outcomes; obligation-local repair. |
| `REQ-06` | §5.2 | Portal Engine: structured endpoints, strict relation kinds, 4 Frozen Coherence Tests, real Parity Gate (`Form <= Inf`), pure-NumPy SVD fiber ($\Delta, I_{RE}$), bipartite connected-component $n_{\text{ind}}$, $H(n)$, incidence verification, claim-dependency transport, revision-hash staleness, contradiction demotion. |
| `REQ-07` | §5.3 | Coherence Anchor: Boring Sentence Seed rank order, geodesic propagation, 4 tests, LFL demotion outside cone, `Form → Diag → Inv → Inf` compaction with indestructible task + hard NML floor. |
| `REQ-08` | §3, §9 | Claim-Truth AST verifier (unchecked guarded writes + vacuous exception success) & fail-closed deterministic verifier adapter. |
| `REQ-09` | §5.4 | 2-Tier Scoped Memory: Markdown Working Set + §7 natural-use forbidden phrases; strict `global\|user\|project\|thread` scopes; verbatim `MAXIMUM` bookmarks; 30-day forget/restore/purge tombstones + audit log; hybrid FTS5 + vector recall. |
| `REQ-10` | §5.4 | Bi-Temporal KG (verbatim excerpt + `sha256` span check, `valid_time_start/end`, `superseded_by_edge_id`, contradiction boundaries, bounded multi-hop traversal) + proposal-only Idle Dreaming-Lite. |
| `REQ-11` | §4 Mode B, §8 | BOSS-Lite Controller (`PLANNER → WORKER → VERIFIER → CRITIC`), Task Envelope (NML + LFL + memory), cross-provider critic enforcement, obligation-local repair, `S-Head` crisis veto → Coherence Anchor, OpenAI & Anthropic provider adapters + OpenHarness `WorkerRunner` seam. |
| `REQ-12` | §4 Mode A, §7 | MCP Server (`braind mcp`, stdio + Streamable HTTP), full tool/resource surface, mid-thread provider handoff persistence. |
| `REQ-13` | §6, §9–§10 | 10-table SQLite schema, CLI (`init/mcp/status/doctor/dream/serve-events`), local HTTP/SSE telemetry contract, honest `CAPABILITIES.json`, and all 11 negative-control tests. |

---

# 2. Plan Decomposition

- **Architecture & Port Diagrams:** Master System Architecture Diagram (§1.1), End-to-End Request & State Sequence Diagram (§1.2), and 9-row AI-LAB → LATTICE-BRAIN Port & Superfluous-Code Pruning Matrix (§1.3).
- **Core Packages:** `constants.py`, `config.py`, `db/{schema,store,vectors}.py`, `plr/{models,engine,closure,coherence_anchor}.py`, `portals/engine.py`, `verifiers/claim_truth.py`, `memory/{working_set,store,kg,dreaming}.py`, `boss/{providers,controller}.py`, `mcp_server/{server,tools,resources}.py`, `observability/http_server.py`, `cli.py`.
- **Governance & Docs:** `CAPABILITIES.json` + truthfulness conformance test, `README.md`, 3-pass Full Testing + adversarial stress suite.

---

# 3. Requirement Matching & Initial Gap Discovery

Initial QA pass against `PLAN.md` v1 caught **5 under-specified behavioral contracts** (zero architectural errors, all minor/major detail gaps):
1. `GAP-01 (Major)` — Deterministic-overrides-intuition automatic `counterexample` witness attachment was mentioned in requirements but lacked exact `PLREngine` transition semantics.
2. `GAP-02 (Major)` — Obligation-local repair lacked an explicit MCP tool (`plr_repair_obligation`) and graph-traversal specification.
3. `GAP-03 (Major)` — Formalism-safe compaction (`Form → Diag → Inv → Inf`) lacked explicit function contract & wiring into `brain_context_pack`.
4. `GAP-04 (Major)` — Portal staleness invalidation needed explicit revision-hash recomputation contract on `portal_transport`.
5. `GAP-05 (Minor)` — Memory forget/restore/purge lifecycle needed explicit FTS5/vector de-index, re-index, and `purge_expired_memories` contract.

**Resolution Applied Immediately:** All 5 contracts were added explicitly in `PLAN.md` §6.3.1 (and `plr_repair_obligation` added to the MCP tool surface) before re-scoring the PASS/FAIL matrix below.

---

# 4. PASS / FAIL Matrix (Post-Patch Re-Audit)

| Requirement ID | Spec Requirement | Plan Coverage | Completeness | Correctness | Status |
|---|---|---|---|---|---|
| `REQ-01` | Standalone product, zero AI-LAB coupling, API-only models | `PLAN.md` §1, §1.3, §5, §8 | FULL | CORRECT | **PASS** |
| `REQ-02` | Single sidecar, single SQLite WAL DB, single `constants.py` → CHECKs | `PLAN.md` §1.1, §6.1, §6.2, Step 1 | FULL | CORRECT | **PASS** |
| `REQ-03` | Obligation Graph compiler, non-empty gate, zero-`eval` `SatisfactionSpec` | `PLAN.md` §1.3, §6.1–6.2, Step 2 | FULL | CORRECT | **PASS** |
| `REQ-04` | PML/NML/LFL, hard NML wall (`NO_PATH`), 20-op branching, $S_b$, dominance, caps | `PLAN.md` §1.2, §6.1–6.2, Step 2 | FULL | CORRECT | **PASS** |
| `REQ-05` | Monotonic Proof Ladder, `0.50` cap, `0.80` gate, 4 closures, deterministic override, local repair | `PLAN.md` §6.1, §6.3.1 #1–#2, Step 2 | FULL | CORRECT | **PASS** |
| `REQ-06` | Portals: SVD $\Delta/I_{RE}$, bipartite $n_{\text{ind}}$, $H(n)$, incidence, 4 tests, real Parity, transport, staleness | `PLAN.md` §1.3, §6.2, §6.3.1 #4, §14, Step 4 | FULL | CORRECT | **PASS** |
| `REQ-07` | Coherence Anchor + real `parity_ok` + `Form→Diag→Inv→Inf` compaction wired to context pack | `PLAN.md` §1.3, §3, §6.3.1 #3, Step 3 | FULL | CORRECT | **PASS** |
| `REQ-08` | Claim-truth AST linter + fail-closed deterministic verifier | `PLAN.md` §1.3, Step 3 | FULL | CORRECT | **PASS** |
| `REQ-09` | Working Set + §7 rules, strict scopes, bookmarks, 30d forget/restore/purge, hybrid recall | `PLAN.md` §6.2, §6.3.1 #5, Step 5 | FULL | CORRECT | **PASS** |
| `REQ-10` | Verbatim-hashed bi-temporal KG + bounded traversal + proposal-only Idle Dreaming-Lite | `PLAN.md` §1.3, §6.2, Step 5 | FULL | CORRECT | **PASS** |
| `REQ-11` | BOSS-Lite (`PLANNER→WORKER→VERIFIER→CRITIC`), cross-provider critic, `S-Head` crisis, OpenAI/Anthropic adapters | `PLAN.md` §4, §13 #5, §14 #4, Step 6 | FULL | CORRECT | **PASS** |
| `REQ-12` | MCP Server (stdio + HTTP, 17 tools, 3 resources) + mid-thread handoff | `PLAN.md` §6.3, Step 7 | FULL | CORRECT | **PASS** |
| `REQ-13` | 10-table DDL, CLI, local HTTP/SSE telemetry, honest `CAPABILITIES.json`, 11+ negative controls | `PLAN.md` §6.2, §6.4, §8–§11, Steps 7–8 | FULL | CORRECT | **PASS** |

---

# 5. Gap Analysis

- **Critical Gaps:** `0`
- **Major Gaps:** `0` (4 found in pass 1, all 4 resolved in `PLAN.md` §6.3.1)
- **Minor Gaps:** `0` (1 found in pass 1, resolved in `PLAN.md` §6.3.1)

---

# 6. Cross-System Validation Report

- **Architecture:** Clean two-process boundary; zero `AI-LAB` coupling; BOSS-Lite preserves canonical authority (no worker self-certification; independent verification).
- **Data:** All 10 table families explicitly specified with generated SQLite `CHECK` constraints and WAL concurrency settings.
- **APIs / Events:** All 17 MCP tools, 3 `brain://` resources, and 3 local HTTP/SSE endpoints defined; every mutation emits a typed `run_events` row.
- **Observability / Inventory / Docs:** `braind status`, `braind doctor`, `braind serve-events`, `CAPABILITIES.json` + truthfulness test, and `README.md` all planned explicitly.
- **Testing:** Unit, integration, MCP E2E, negative controls, and Pass-2 adversarial stress suite fully mapped.

---

# 7. Execution Readiness Decision

## Execution Status: **READY**

All 13 decomposed spec requirements pass with FULL completeness and CORRECT architectural placement. Zero blocking gaps remain.

---

# 8. Proposed Fixes

All 5 gaps discovered during audit have already been patched into `LATTICE-BRAIN/workflow/PLAN.md` §6.3 and §6.3.1.

---

# 9. Self-Critique

- Verified that Phase 2 OpenHarness CLI subprocess integration and Phase 4 T3 Electron React UI are **explicitly marked non-goals for Sidecar v1** and will be recorded as `specified (0%)` in `CAPABILITIES.json` — preventing any inflated inventory claim.
- Verified that AI-LAB's two real latent defects (`parity_ok` vacuity and `len(fiber_nodes)` instead of bipartite $n_{\text{ind}}$) are explicitly called out for real fixes, not blindly ported.

---

# 10. Final QA Verdict

**PASS — APPROVED FOR `IMPLEMENTATION`.**
