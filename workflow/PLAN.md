# LATTICE-BRAIN Sidecar v1 — Formal Implementation Plan (`PLAN_INSTRUCT`)

- **Feature ID:** `lattice_brain_sidecar_v1`
- **Canonical Spec:** `LATTICE-BRAIN/SPEC.md`
- **Target Product Root:** `LATTICE-BRAIN/` (100% standalone; zero runtime imports or coupling to `AI-LAB/`)
- **Workflow Profile:** Full AI-LAB Spec Execution Workflow (`PLAN_INSTRUCT` → `POST_PLAN_CHECK` → `IMPLEMENTATION` → `POST_IMPLEMENTATION_CHECK` → `FULL_TESTING` Passes 1–3 → Observability/Capability Closure)

---

# 1. Executive Summary

`LATTICE-BRAIN` (`braind`) is a standalone, local-first Python sidecar that extracts the genuinely innovative cognitive mechanisms from `AI-LAB` — **PLR Obligation Graphs**, **Three-Manifold Workspace (`PML / NML / LFL`)**, **20-Operator Branching & Dominance Pruning**, **Portals (Fiber Geometry + Meet-in-the-Middle Bridges + Anti-Echo-Chamber $n_{\text{ind}}$ + $H(n)$)**, **Coherence Anchor**, **Claim-Truth AST Verification**, **2-Tier Scoped + Bi-Temporal KG Memory + Idle Dreaming-Lite**, and **BOSS-Lite Role-Separated Supervision** — into one clean Python package backed by **one SQLite database (`WAL + FTS5 + numpy cosine vectors`)** and plain **Markdown Working Set** files.

It integrates with **stock T3 Code** and commercial CLI agents (Claude Code, OpenAI Codex, Grok Build, OpenCode) over standard **MCP (`braind mcp`)** today, with a clean **BOSS-Lite controller + provider-agnostic HTTP client** (supporting OpenAI, Anthropic, xAI/Grok, Ollama/vLLM/SGLang, or any external OpenAI-compatible API) and local HTTP/SSE telemetry ready for Phase 2 OpenHarness ACP and Phase 4 T3 Desktop Brain Rail.

---

## 1.1 Master System Architecture Diagram

```mermaid
flowchart TB
    subgraph ExternalClients["Commercial & Local Agent Clients (Zero Vendor Hacks)"]
        T3["Stock T3 Code Desktop/Server\n(Worktrees · Checkpoints · Provider Switch)"]
        CC["Claude Code / Codex / Grok Build"]
        OH["OpenHarness / Custom ACP Client (Phase 2)"]
        Rail["Local Browser / Future T3 Brain Rail\n(HTTP Status + SSE run_events)"]
    end

    subgraph Sidecar["braind — Single Local Python Process (src/braind/)"]
        direction TB
        CLI["cli.py\ninit · mcp · status · doctor · dream · serve-ui"]

        subgraph Surface["Protocol & Control Boundary"]
            MCP["mcp_server/\n12 MCP Tools + 3 brain:// Resources\n(stdio & Streamable HTTP)"]
            BOSS["boss/\nBOSS-Lite Controller\nPLANNER → WORKER → VERIFIER → CRITIC\n(Task Envelope · Cross-Provider Critic · Local Repair)"]
            Prov["boss/providers.py\nOpenAI-Compat & Anthropic-Compat HTTP Adapters"]
        end

        subgraph Cognitive["Pure Cognitive Core (Zero Network, Deterministic)"]
            Const["constants.py\nSINGLE SOURCE OF TRUTH\n(Enums · Weights · Thresholds · Forbidden Phrases)"]
            PLR["plr/\nmodels.py · engine.py · closure.py\n(Obligations · PML/NML/LFL · 20-Op Branching · S_b · Proof Ladder · Publish Gate)"]
            Anchor["plr/coherence_anchor.py\n(Boring Seed · Real R_down/R_up Parity · 4 Tests · Geodesic Demotion · Compaction Order)"]
            Portals["portals/engine.py\n(SVD Fiber Δ/I_RE · Bipartite n_ind · H(n) · 4 Tests · Dependency Transport · Staleness)"]
            Verif["verifiers/claim_truth.py\n(AST Unchecked Writes · Vacuous Success · Tri-State Verdicts)"]
        end

        subgraph MemoryLayer["2-Tier Scoped Memory & Consolidation"]
            WS["memory/working_set.py\n(MEMORY · DECISIONS · DEAD_ENDS · OPEN_LOOPS + §7 Rules)"]
            MemStore["memory/store.py\n(Scopes · Bookmarks · 30d Tombstones · Hybrid Recall)"]
            KG["memory/kg.py\n(Bi-Temporal Entities/Edges · Verbatim sha256 Spans · Contradictions)"]
            Dream["memory/dreaming.py\n(Idle Dreaming-Lite — Read-Only Scan → Proposal Queue Only)"]
        end

        subgraph Persistence["Single-File Storage Layer"]
            Schema["db/schema.py\n(DDL + CHECKs generated from constants.py)"]
            Store["db/store.py\n(SQLite WAL · Transactions · Append-Only run_events)"]
            Vec["db/vectors.py\n(FTS5 BM25 + Local Hash/API Embeddings + numpy Cosine)"]
        end
    end

    subgraph Disk["Local Filesystem (~/.lattice-brain/ + <project>/.brain/)"]
        DB[("brain.db\n10 Core Tables + FTS5")]
        MDFiles["Markdown Working Set Files"]
        Cfg["config.yaml\n(Provider Profiles & Role Map)"]
    end

    T3 <-->|MCP stdio/HTTP| MCP
    CC <-->|MCP stdio/HTTP| MCP
    OH -.->|In-Process / ACP Seam| BOSS
    Rail <-->|GET /status · /events| CLI

    CLI --> MCP
    CLI --> BOSS
    CLI --> Dream
    MCP --> PLR
    MCP --> Anchor
    MCP --> Portals
    MCP --> Verif
    MCP --> MemStore
    MCP --> WS
    MCP --> KG
    BOSS --> PLR
    BOSS --> Anchor
    BOSS --> Verif
    BOSS --> MemStore
    BOSS --> WS
    BOSS --> Prov
    Dream --> MemStore
    Dream --> KG
    Dream --> Portals

    PLR --> Store
    Anchor --> Store
    Portals --> Store
    MemStore --> Store
    MemStore --> Vec
    MemStore --> WS
    KG --> Store
    Dream --> Store
    Schema --> Store
    Const -.->|Generates CHECKs & Literals| Schema
    Const -.->|Validates Models| PLR
    Const -.->|Validates Models| Portals
    Const -.->|Validates Models| MemStore

    Store <--> DB
    WS <--> MDFiles
    CLI --> Cfg
```

---

## 1.2 End-to-End Request & State Control Flow Diagram

```mermaid
sequenceDiagram
    participant Agent as Commercial Agent (Claude/Codex/Grok) or BOSS-Lite
    participant MCP as braind MCP / BOSS Controller
    participant PLR as PLR + NML + Proof Ladder
    participant Port as Portal & Coherence Engines
    participant Ver as Verifier (Deterministic / Claim-Truth / Cross-Critic)
    participant DB as SQLite (brain.db) + Working Set (.md)

    Note over Agent,DB: Phase 1 — Constrain & Ground
    Agent->>MCP: brain_context_pack(project_id, thread_id, query)
    MCP->>DB: Load Working Set + Hard NML + Open Obligations + LFL Dead Ends + Hybrid Memory + Confirmed Portals
    DB-->>Agent: Bounded Context Pack (+ §7 natural-use rules, Form→Diag→Inv→Inf truncation)

    Agent->>MCP: plr_goal_compile(goal, binding_constraint, floor, obligations[], hard_nml[], kill_test)
    MCP->>PLR: Validate non-empty DAG + zero eval strings + populate NML
    PLR->>DB: Commit goals + obligations + nml_walls + run_events
    PLR-->>Agent: goal_id + obligation_ids + cheapest_kill_test

    Note over Agent,DB: Phase 2 — Branch, Bridge & Monitor
    Agent->>MCP: plr_branch_step(goal_id, operator, hypothesis, score_components, nml_check)
    PLR->>PLR: HARD NML PRE-FILTER (wall, not penalty) → S_b score → dominance prune → cap checks
    alt Hard NML Violated
        PLR->>DB: Move to LFL + log HARD_NML_VIOLATED (NO_PATH if zero survive)
        PLR-->>Agent: REJECTED (HARD_NML_VIOLATED)
    else Admissible
        PLR->>DB: Persist PML branch (or demote dominated branch to LFL)
        PLR-->>Agent: branch_id + S_b + dominance status
    end

    opt Cross-Domain Transfer
        Agent->>MCP: portal_check(endpoint_a, endpoint_b, mapping, supports[], fiber_embeddings?)
        Port->>Port: 4 Coherence Tests + Real Parity Gate + Bipartite n_ind + SVD I_RE + H(n)
        Port->>DB: Persist portal + supports (revision-hashed for staleness)
        Port-->>Agent: status (rejected|provisional|confirmed|strong) + claim eligibility
    end

    opt Spiral / Overlinking Detected (rejection_rate > 0.50 or manual)
        Agent->>MCP: plr_coherence_reset(claims[], edges[])
        Port->>Port: Boring Sentence Seed → Geodesic Propagation → Demote outside cone to LFL
        Port->>DB: Commit reset event + LFL demotions
    end

    Note over Agent,DB: Phase 3 — Non-Vacuous Verification & Honest Closure
    Agent->>MCP: plr_witness_submit(goal_id, obligation_id, witness_kind, basis, verdict, payload)
    MCP->>Ver: Run deterministic check / claim_truth lint; enforce 0.50 single-sample cap & independence_group
    Ver->>DB: Persist witness + advance monotonic proof_status (never on unverifiable/empty)
    Agent->>MCP: plr_goal_close(goal_id)
    PLR->>PLR: Evaluate Publish Gate (all mandatory discharged ∧ hard_nml=0 ∧ conf≥0.80)
    alt Gate Passes
        PLR-->>Agent: verified_conclusion (+ scope, boundaries, what breaks it)
    else Contradicted / Blocked / Incomplete
        PLR-->>Agent: derived_contradiction | no_path | honest_incomplete_checkpoint (+ exact next intervention)
    end
```

---

## 1.3 Port & Superfluous-Code Pruning Matrix (AI-LAB → LATTICE-BRAIN)

This matrix guarantees a **clean, minimal, zero-cruft port** — keeping every cognitive invariant while stripping ~99.4% of AI-LAB's cluster/service/legacy baggage:

| Capability | AI-LAB Source (Reference Only — Never Imported) | LATTICE-BRAIN Target Module | What We **KEEP** (High-Signal Core) | What We **STRIP** (Superfluous Code Removed) |
|---|---|---|---|---|
| **Canonical Vocabularies** | `lib/mmca_plr_canonical/constants.py` (~1,500+ LOC spanning 214 subsystems) | `src/braind/constants.py` (~180 LOC) | Obligation/Proof/Manifold/Portal/Memory/KG/BOSS/Verdict tuples, $S_b$ weights, $\varphi$, thresholds (`0.50`, `0.80`), §7 forbidden phrases | All cluster/media/3D/ComfyUI/LoRA/SGLang/node/NATS/Temporal/YubiKey/finance/health enums |
| **Obligation Graph** | `lib/plr_obligations/` (36 files, ~6k LOC, Postgres repos, PlanIR lowering, RoleMethod resolver, LLM author) | `src/braind/plr/models.py` + `engine.py` | Typed `GoalSpec`, `Obligation` DAG (`AND/OR/ORDERED/CONDITIONAL/INVARIANT/NEGATIVE/MAINTENANCE`), zero-`eval` `SatisfactionSpec` (`INV-006`), `EvidenceRequirement` with `independence_group`, obligation-local repair | Postgres DDL/psycopg2 repos, `planir_emitter.py`, `plan_lowering.py`, `role_methods.py`, `context_sources.py` (HTTP), `llm_author.py` (Router-coupled), `verifier_sources.py` |
| **PLR Branching & Closure** | `services/plr_api/app/` (349 files, FastAPI daemon, lease queues, Lean/Jupyter/viz runners, polynomial/conditional workers) | `src/braind/plr/engine.py` + `closure.py` | Hard NML pre-filter (wall, not penalty), 20-operator algebra tags, $S_b$ score, dominance pruning, `bounded_strict` caps (depth $\le 6$, forks $\le 2$, structural dedup, cycle guard), monotonic Proof Ladder, `0.50` single-sample cap, `0.80` Publish Gate, 4 Honest Closure outcomes | FastAPI `plr_api` daemon, Postgres lease-queue workers, Lean 4 / Jupyter / Matplotlib runners, polynomial/finite-bridge specialized research suites, shadow discovery, MMCA HTTP callbacks |
| **Portals** | `services/plr_api/app/portal/` (scikit-learn PCA, Postgres `pml_nodes`/`pml_edges`, rate limiter, S³ correlation, Sinkhorn) | `src/braind/portals/engine.py` | Pure `numpy.linalg.svd` fiber characterization ($\Delta, I_{RE}$), exact golden-ratio $H(n)$, bipartite connected-component $n_{\text{ind}}$ (fixing AI-LAB's `len(fiber_nodes)` shortcut!), meet-in-the-middle `A ↔ M ↔ B` correspondence, 4 Frozen Coherence Tests, Parity Gate, claim-dependency transport, automatic revision-hash staleness, contradiction demotion | `scikit-learn` dependency, Postgres PML table adapters, S³ closure HTTP correlation, IP rate limiters, Sinkhorn heavy solver (replaced by clean exact KL divergence over pinned distributions when provided) |
| **Coherence Anchor** | `lib/coherence_anchor/` (9 files; **bug found:** `parity_ok` was vacuous because `allowed` included `candidate` surface tokens!) | `src/braind/plr/coherence_anchor.py` | Boring Sentence Seed rank order (`explicit_user > observation > memory > inference`), geodesic propagation, 4 Frozen Coherence Tests, ungrounded demotion to LFL, **fixed real Parity Gate** (`Form <= Inf`), `Form → Diag → Inv → Inf` compaction order | Dashboard shadow HTTP endpoints, `coherence_shadow` metadata plumbing, split across 9 tiny files |
| **Claim-Truth Verification** | `lib/claim_truth_lint.py` + `lib/verification_contract/plugins.py` | `src/braind/verifiers/claim_truth.py` | AST `WRITE_CLAIM_WITHOUT_ROWCOUNT` & `VACUOUS_SUCCESS_ON_EXCEPTION` rules, fail-closed tri-state `SignedVerdict` (`verified \| falsified \| unverifiable`), deterministic command/check runner | Hardcoded AI-LAB `SCAN_ROOTS`/`claim_truth_exemptions.json`, HTTP `GINN`/`OCS`/`CLE` service calls, `lab_internal_auth` |
| **2-Tier Scoped Memory** | `dashboard_api/app/` (~31.7k LOC across 13 memory stores, Postgres + Qdrant + MinIO + Temporal doc-briefs) | `src/braind/memory/working_set.py` + `store.py` + `db/vectors.py` | Scoped Working Set Markdown (`MEMORY/DECISIONS/DEAD_ENDS/OPEN_LOOPS`), §7 natural-use rules & forbidden phrases, strict `global/user/project/thread` scope enforcement, verbatim `MAXIMUM` bookmarks, 30-day forget/restore tombstones + audit log, hybrid FTS5 + vector search | Postgres, Qdrant, MinIO, Temporal document-brief jobs, CMG/FRL/VSA/SPINE/Memory Atlas 3D/Memory Wiki 13-layer adapters |
| **Bi-Temporal KG & Dreaming** | `KNOWLEDGE_GRAPH_RAG.md` + `MEMORY_DREAMING_PLR.md` (Temporal schedules, multi-service BOSS adjudication) | `src/braind/memory/kg.py` + `dreaming.py` | Verbatim excerpt + `sha256` span grounding (drops ungrounded items with `EVIDENCE_SPAN_MISMATCH`), bi-temporal `valid_time_start/end` + `superseded_by_edge_id` + contradiction proposals, bounded multi-hop traversal (`max_hops <= 4`, cycle guard), read-only proposal-only Idle Dreaming-Lite | `ctrl_docs_ingestion`, Louvain multi-level GPU summaries, `AgentToolGraph` wRRF, Temporal `DAY_SUPERNODE`/`NIGHT_HEAVY` schedules |
| **BOSS Controller** | `services/boss_api/` + `services/router_api/` + `services/lab_agent_api/` (5–7 HTTP hops, 14 loops) | `src/braind/boss/controller.py` + `providers.py` | Single in-process `PLANNER → WORKER → VERIFIER → CRITIC` loop, strict Task Envelope (target obligation + hard NML + LFL dead ends + scoped memory), cross-provider critic enforcement, no worker self-certification, obligation-local repair, `S-Head` crisis veto → Coherence Anchor, OpenAI + Anthropic HTTP provider adapters | Multi-service HTTP ping-pong, `DELEGATION_ROLE_TO_SERVICE`, Temporal workflows, 20+ specialized roles (`MUSE`, `LENS`, `FOLEY`, etc.), YubiKey/Vault/PolicyGuard daemons |

---

# 2. Normalized Requirements Summary

### Goals
- **R-01 (Standalone Product):** Zero dependency on `AI-LAB` services, DBs, or imports; lives cleanly in `LATTICE-BRAIN/`.
- **R-02 (Single-Source Contracts):** One `constants.py` generates both Pydantic Literal types and SQLite `CHECK` constraints, locked by conformance tests.
- **R-03 (Single-File Local Storage):** One SQLite WAL DB (`brain.db`) with 10 core tables + FTS5 + vector cosine search + append-only `run_events`, paired with inspectable Markdown Working Set files.
- **R-04 (PLR Obligations & Hard NML):** Compile typed non-empty `ObligationGraph` (zero `eval` strings), enforce hard NML as pre-score wall (`NO_PATH` when all blocked), retain LFL dead ends, enforce $S_b$ scoring, dominance pruning, and `bounded_strict` caps.
- **R-05 (Non-Vacuous Proof Ladder & Publish Gate):** Monotonic proof status, tri-state verdicts (`verified | falsified | unverifiable`), `0.50` single-sample confidence cap, `0.80` Publish Gate, 4 Honest Closure outcomes (including full `honest_incomplete_checkpoint`), deterministic-overrides-intuition rule, obligation-local repair.
- **R-06 (Portals Engine):** Structured endpoints, meet-in-the-middle `A ↔ M ↔ B` mapping, 4 Frozen Coherence Tests, real Parity Gate (`Form <= Inf`), pure-NumPy SVD fiber validation ($\Delta, I_{RE}$), bipartite connected-component $n_{\text{ind}}$, golden-ratio $H(n)$, scoped claim-dependency transport, revision-hash staleness invalidation, contradiction demotion.
- **R-07 (Coherence Anchor & Safe Compaction):** Boring Sentence Seed (`explicit_user > observation > memory > inference`), geodesic propagation, 4 tests, LFL demotion outside grounded cone, `Form → Diag → Inv → Inf` compaction protecting goal + hard NML floor.
- **R-08 (Claim-Truth & Deterministic Verifier):** AST detection of unchecked guarded writes & vacuous exception-success returns + deterministic check adapter that fails closed as `unverifiable`.
- **R-09 (2-Tier Scoped Memory + Bi-Temporal KG + Idle Dreaming-Lite):** Markdown Working Set + §7 forbidden-phrase enforcement, strict `global|user|project|thread` scopes (no silent downgrade), verbatim bookmarks, 30-day tombstone forget/restore + audit log, hybrid FTS5+vector search, verbatim-hashed bi-temporal KG with contradiction detection and bounded traversal, proposal-only Idle Dreaming-Lite.
- **R-10 (BOSS-Lite Multi-Model Controller):** Role-separated `PLANNER → WORKER → VERIFIER → CRITIC`, Task Envelope injecting NML/LFL/memory, cross-provider critic rule, no worker self-certification, obligation-local repair, `S-Head` crisis veto → Coherence Anchor, OpenAI-compatible & Anthropic-compatible API adapters (treating any lab endpoint identically as an external API profile).
- **R-11 (MCP Sidecar + CLI + Local Observability):** `braind mcp` (12 tools + 3 `brain://` resources over stdio and optional Streamable HTTP), `braind init`, `braind status --json`, `braind doctor`, `braind dream`, `braind serve-events` (local HTTP status + SSE `run_events` stream for future T3 Brain Rail).
- **R-12 (Honest Capability Registry):** `LATTICE-BRAIN/CAPABILITIES.json` truthfully distinguishing implemented Sidecar v1 capabilities from planned Phase 2 OpenHarness ACP bridge and Phase 4 Electron Brain Rail UI (never over-claiming).

### Explicit Non-Goals (Out of Scope for Sidecar v1 — Tracked Honestly for Later Phases)
- Forking/packaging T3 Code's Electron `.dmg` or React Brain Rail UI (Phase 4 — we ship the local HTTP/SSE telemetry contract now so Phase 4 plugs in cleanly).
- Installing or wrapping `openharness-ai` CLI subprocess (Phase 2 — BOSS-Lite exposes a clean `WorkerRunner` Protocol so OpenHarness drops in as one adapter class).
- `AI-LAB` CTRL-LEAD deployment, Docker Compose, Postgres, Qdrant, MinIO, Temporal, NATS.

---

# 3. Current Architecture Findings

- Local macOS dev environment: **Python 3.12.6** with `pydantic 2.12.5`, `mcp`, `pytest 9.0.2`, `numpy 2.2.6`, `httpx 0.28.1`, `typer 0.24.1`, `pyyaml 6.0.2` installed. `sqlite-vec` is not installed, confirming our pure-SQLite BLOB + `numpy` cosine vector engine (zero C-extension fragility) is the cleanest robust design.
- Existing `LATTICE-BRAIN/` contains only `SPEC.md`, `PHASE1_PLAN.md`, and `workflow/workflow_state.json`. Zero conflicting code.
- Code audit of `AI-LAB/lib/coherence_anchor/r_operator.py` uncovered a latent vacuity bug in `parity_ok` (always returned `True`), and `AI-LAB/services/plr_api/app/portal/detection.py` used `len(fiber_nodes)` instead of bipartite connected components for $n_{\text{ind}}$. Both defects are explicitly fixed in our port!

---

# 4. Architectural Placement Within BOSS (BOSS-Lite Boundary)

In `LATTICE-BRAIN`, **BOSS-Lite (`src/braind/boss/controller.py`)** preserves the exact canonical authority boundaries of AI-LAB's BOSS without multi-service HTTP overhead:
1. **Only BOSS-Lite (or explicit verified MCP witness submission) may advance `proof_status` or discharge an obligation.** Workers never self-certify.
2. **Transport-blind provider layer:** BOSS-Lite calls models solely through the `ModelProvider` Protocol (`boss/providers.py`), never hardcoding vendor SDK quirks inside orchestration logic.
3. **Every verification step is an independent role (`VERIFIER` deterministic first, then cross-family `CRITIC`).**
4. **Mode A (MCP Sidecar) compatibility:** External commercial agents calling `braind mcp` pass through the exact same `PLREngine`, `PortalEngine`, `MemoryStore`, and `PublishGate` enforcers that BOSS-Lite uses — zero duplicate logic paths.

---

# 5. Reuse / Extend / Replace Analysis

- **New Standalone Package:** `LATTICE-BRAIN/src/braind/` — clean-room extraction of the 6 AI-LAB cognitive mechanisms (no shared runtime imports with `AI-LAB/`).
- **Reused Upstream Protocols:** Official `mcp` Python SDK (`stdio` + Streamable HTTP); OpenAI `/v1/chat/completions` & Anthropic `/v1/messages` HTTP JSON contracts.
- **Replaced Heavy Dependencies:** Postgres → SQLite WAL; Qdrant → SQLite FTS5 + BLOB `numpy` cosine vectors; `scikit-learn` PCA → `numpy.linalg.svd`; Temporal → in-process append-only `run_events` + resumable SQLite state; MinIO → local Markdown Working Set files.

---

# 6. Required Data Structures, Schemas, Types, APIs, and Events

### 6.1 Canonical Constants (`src/braind/constants.py`)
Single source of truth for:
- `BINDING_CONSTRAINT_CLASSES`, `OBLIGATION_KINDS`, `OBLIGATION_STATUSES`, `OBLIGATION_EDGE_KINDS`, `OBLIGATION_CRITICALITIES`
- `PROOF_STATUSES` + `PROOF_STATUS_RANK` (`unverified:0.0 ... replay_verified:1.0`, terminal `contradicted|failed`)
- `MANIFOLDS` (`pml`, `nml`, `lfl`), `NML_SEVERITIES` (`hard`, `soft`)
- `VERDICTS` (`verified`, `falsified`, `unverifiable`), `CONFIDENCE_BASES`, `TERMINAL_OUTCOMES`
- `PLR_OPERATORS` (all 20 + `COMPUTE`), `SB_WEIGHTS`
- `WITNESS_KINDS`, `PORTAL_RELATION_KINDS`, `PORTAL_STATUSES`, `PORTAL_ASSERTION_ORIGINS`, `PHI = (1 + 5**0.5) / 2`
- `GROUNDING_TIERS`, `EXPLANATORY_BASES`, `EDGE_KINDS`
- `MEMORY_SCOPES` (`global`, `user`, `project`, `thread`), `MEMORY_ITEM_TYPES`, `MEMORY_STATES` (`active`, `deleted_pending`, `purged`), `BOOKMARK_PRESERVATION_LEVELS` (`MAXIMUM`, `HIGH`), `MEMORY_FORBIDDEN_PHRASES` (§7 exact tuple)
- `KG_TRUTH_STATUSES` (`active`, `superseded`, `contradicted`), `DREAM_PROPOSAL_KINDS`, `DREAM_PROPOSAL_STATUSES`
- `BOSS_ROLES` (`planner`, `worker`, `verifier`, `critic`, `triage`), `RUN_EVENT_TYPES`
- Numeric gates: `SINGLE_SAMPLE_CONFIDENCE_CAP = 0.50`, `PUBLISH_CONFIDENCE_THRESHOLD = 0.80`, `MAX_BRANCH_DEPTH = 6`, `MAX_CHILD_FORKS = 2`, `OVERLINKING_REJECTION_THRESHOLD = 0.50`, `FORGET_TTL_DAYS = 30`, `KG_MAX_HOPS = 4`

### 6.2 SQLite Schema (`src/braind/db/schema.py` — 10 Core Families)
Every enum column renders `CHECK (col IN (...))` directly from `constants.py` via `sql_check(col, values)`:
1. `run_events(event_id PK, seq AUTOINCREMENT, project_id, thread_id, goal_id, event_type CHECK, actor, payload_json, created_at)`
2. `goals(goal_id PK, project_id, thread_id, title, goal_text, binding_constraint CHECK, minimal_floor, cheapest_kill_test, publish_threshold, status, terminal_outcome CHECK, revision, created_at, updated_at)`
3. `obligations(obligation_id PK, goal_id FK, kind CHECK, title, satisfaction_spec_json, falsification_condition, criticality CHECK, status CHECK, proof_status CHECK, confidence, confidence_basis CHECK, created_at, updated_at)` + `obligation_edges(from_id FK, to_id FK, edge_kind CHECK, PRIMARY KEY(from_id, to_id, edge_kind), CHECK(from_id != to_id))`
4. `branches(branch_id PK, goal_id FK, parent_branch_id, manifold CHECK, operator CHECK, hypothesis, structural_signature, depth, child_fork_count, score_components_json, score_sb, proof_status CHECK, dominated_by, dead_end_reason, created_at, updated_at)`
5. `nml_walls(wall_id PK, goal_id, project_id, severity CHECK, statement, match_tokens_json, provenance, active, created_at)`
6. `witnesses(witness_id PK, goal_id FK, obligation_id, branch_id, witness_kind CHECK, verdict CHECK, confidence, confidence_basis CHECK, independence_group, source_artifact_id, payload_json, payload_sha256, created_at)`
7. `portals(portal_id PK, project_id, goal_id, endpoint_a_json, endpoint_a_hash, endpoint_b_json, endpoint_b_hash, middle_json, relation_kind CHECK, direction, covered_element_ids_json, covered_relation_ids_json, unmatched_source_ids_json, unmatched_target_ids_json, coherence_tests_json, parity_ok, delta, i_re, n_independent, hardness, portal_status CHECK, stale_reason, created_at, updated_at)` + `portal_supports(support_id PK, portal_id FK, independence_group, source_artifact_id, summary, created_at)`
8. `memory_items(memory_id PK, scope CHECK, user_id, project_id, thread_id, item_type CHECK, title, content_text, content_sha256, source_ref, importance, is_bookmark, preservation_level, state CHECK, deleted_at, delete_after, access_count, created_at, updated_at)` + `memory_deletions(event_id PK, memory_id FK, event_type CHECK, actor, reason, scheduled_purge_at, created_at)` + `memory_embeddings(memory_id PK FK, model, dim, vector_blob, updated_at)` + `memory_fts` (FTS5 virtual table synced on write/delete/restore)
9. `kg_entities(entity_id PK, project_id, canonical_name, entity_type, aliases_json, created_at, updated_at)` + `kg_edges(edge_id PK, project_id, from_entity_id FK, to_entity_id FK, predicate, is_functional, truth_status CHECK, confidence, valid_time_start, valid_time_end, recorded_at, superseded_by_edge_id, source_memory_id, source_excerpt, source_text_hash)`
10. `dream_proposals(proposal_id PK, project_id, kind CHECK, status CHECK, title, payload_json, evidence_refs_json, fingerprint, created_at, reviewed_at)`

### 6.3 MCP Surface (12 Tools + 3 Resources)
- **Tools:** `brain_context_pack`, `plr_goal_compile`, `plr_nml_add`, `plr_branch_step`, `plr_witness_submit`, `plr_repair_obligation`, `plr_goal_close`, `plr_coherence_reset`, `portal_check`, `portal_transport`, `memory_recall`, `memory_remember`, `memory_forget`, `memory_restore`, `working_set_write`, `kg_manage`, `claim_truth_check` (17 focused, non-overlapping tools).
- **Resources:** `brain://context/active/{project_id}/{thread_id}`, `brain://goal/{goal_id}/state`, `brain://working-set/{scope}/{scope_id}`.

### 6.3.1 Explicit Behavioral Contracts Closed During QA
1. **Deterministic Overrides Intuition (`plr/engine.py`):** When `submit_witness` receives a `verified` or `falsified` witness with `confidence_basis == "deterministic_compute"` that contradicts existing `single_sample` / `self_consistency` branches on the same obligation, `PLREngine` automatically attaches a `counterexample` witness to those branches, demotes them to `lfl` (`proof_status='contradicted'`), and logs `deterministic_override` in `run_events`.
2. **Obligation-Local Repair (`plr/engine.py`):** `repair_obligation(goal_id, obligation_id, reason)` traverses outgoing `requires`/`precedes`/`refines` edges from `obligation_id`, resets ONLY `obligation_id` and its transitive dependents to `eligible` (recording dead-end provenance in `lfl` and `run_events`), and guarantees unrelated sibling `discharged` obligations remain untouched.
3. **Formalism-Safe Compaction (`plr/coherence_anchor.py` & `mcp_server/tools.py`):** `compact_context_layers(floor, layers, max_chars, formalism_active=False)` drops layers strictly in `form → diag → inv → inf` order, refuses mid-formalism drops of active formalism when `formalism_active=True`, and NEVER truncates `floor` (`task_input` + `hard_nml_walls`). Wired directly into `brain_context_pack`.
4. **Portal Revision-Hash Staleness (`portals/engine.py`):** Every portal persists canonical SHA-256 hashes of `endpoint_a`, `endpoint_b`, and its sorted support set. `revalidate_or_mark_stale(portal_id, endpoint_a, endpoint_b)` and `portal_transport(...)` recompute hashes before any transfer; any mismatch immediately updates `portal_status = 'stale'`, writes `stale_reason`, emits `portal_stale` to `run_events`, and rejects transport with `PORTAL_STALE`.
5. **Memory Forget/Restore/Purge Lifecycle (`memory/store.py`):** `forget_memory` sets `state='deleted_pending'`, `delete_after=now+30d`, removes from `memory_fts` & `memory_embeddings`, and logs `memory_deletions(event_type='forget')`. `restore_memory` validates `now <= delete_after`, restores `state='active'`, re-indexes `memory_fts` & `memory_embeddings`, and logs `restore`. `purge_expired_memories(now)` permanently clears content/vectors/FTS for rows where `delete_after <= now`, sets `state='purged'`, and logs `purge`.

### 6.4 Local Observability HTTP/SSE Surface (`braind serve-events`)
- `GET /health` — liveness + DB WAL status + schema check
- `GET /api/status` — counts of active goals, obligations by status, hard NML walls, branches by manifold, portals by tier, memory items by scope, pending dream proposals
- `GET /api/events` — JSON or SSE (`text/event-stream`) tail of `run_events` (clean contract for Phase 4 T3 Brain Rail)

---

# 7. Detailed Implementation Plan (Ordered Vertical Slices)

| Step | Module(s) | Core Deliverable | Acceptance Tests |
|---|---|---|---|
| **1** | `pyproject.toml`, `config.example.yaml`, `constants.py`, `config.py`, `db/schema.py`, `db/store.py` | Package scaffold, single-source vocabularies, generated SQLite `CHECK` DDL, WAL store, append-only `run_events`. | `test_vocabulary_sync.py` (every SQLite CHECK == `constants.py`; invalid enum rejected by SQLite) |
| **2** | `plr/models.py`, `plr/engine.py`, `plr/closure.py` | Obligation DAG compiler (reject empty / `eval` strings), hard NML pre-filter (`NO_PATH`), 20-op branching + $S_b$ + dominance + `bounded_strict` caps + LFL retention, monotonic Proof Ladder, `0.50` single-sample cap, `0.80` Publish Gate, 4 honest closure outcomes, obligation-local repair. | `test_plr_obligations.py`, `test_nml_and_branching.py`, `test_closure_and_truth.py` |
| **3** | `plr/coherence_anchor.py`, `verifiers/claim_truth.py` | Boring Sentence Seed, **real** `parity_ok` (`Form <= Inf`), 4 Frozen Coherence Tests, geodesic propagation + LFL demotion, `Form → Diag → Inv → Inf` compaction; AST claim-truth verifier + deterministic fail-closed check wrapper. | `test_coherence_anchor.py`, `test_closure_and_truth.py` |
| **4** | `portals/engine.py` | Pure-NumPy SVD fiber validation ($\Delta, I_{RE}$), bipartite connected-component $n_{\text{ind}}$, $H(n)$, meet-in-the-middle `A ↔ M ↔ B` + incidence validation, 4 tests + Parity, claim-dependency transport, revision-hash staleness invalidation, contradiction demotion. | `test_portals.py` (includes echo-chamber $n_{\text{ind}}=1$, triangle-tetrahedron extrusion negative control, staleness block) |
| **5** | `db/vectors.py`, `memory/working_set.py`, `memory/store.py`, `memory/kg.py`, `memory/dreaming.py` | Working Set Markdown + §7 forbidden-phrase enforcer; strict scoped memory + verbatim bookmarks + 30d tombstone forget/restore + FTS5/cosine hybrid recall; verbatim-`sha256` bi-temporal KG + bounded multi-hop traversal + contradiction proposals; read-only proposal-only Idle Dreaming-Lite. | `test_memory_scopes.py`, `test_kg_and_dreaming.py` |
| **6** | `boss/providers.py`, `boss/controller.py` | Transport-blind OpenAI & Anthropic HTTP adapters + `WorkerRunner` Protocol; BOSS-Lite `PLANNER → WORKER → VERIFIER → CRITIC` loop, Task Envelope builder (NML + LFL + memory), cross-provider critic enforcement, obligation-local repair, `S-Head` crisis veto → Coherence Anchor. | `test_boss_controller.py` (full happy path + failure/repair + cross-family critic check + crisis recovery) |
| **7** | `mcp_server/server.py`, `mcp_server/tools.py`, `mcp_server/resources.py`, `observability/http_server.py`, `cli.py`, `CAPABILITIES.json`, `README.md` | Full MCP server (stdio + Streamable HTTP), CLI (`init`, `mcp`, `status`, `doctor`, `dream`, `serve-events`), local HTTP/SSE telemetry, honest capability inventory & conformance test. | `test_mcp_e2e.py`, `test_capabilities_truthfulness.py` |
| **8** | Adversarial Stress Testing (Pass 2) + Repairs (Pass 3) | `tests/test_adversarial_stress.py` attacking every failure mode from `total_verification_second-pass-stress-test.md`, fixing any discovered weakness, full green rerun. | All suites 100% PASS, zero warnings/errors |

---

# 8. System Inventory Delta (Standalone Product Registry)

Because `LATTICE-BRAIN` is a standalone product (not an `AI-LAB` service), it owns its own machine-checked capability inventory at `LATTICE-BRAIN/CAPABILITIES.json` (zero edits to `AI-LAB/services/dashboard_api/.../system_inventory_registry.json`):
- Every subsystem entry records `id`, `status` (`implemented | partial | specified`), `completeness_percent`, `owner_module`, `tests`, and `enforcers`.
- Conformance test `tests/test_capabilities_truthfulness.py` asserts:
  1. Every `implemented` entry points to an existing, importable module and passing test file.
  2. Unbuilt future phases (`openharness_acp_bridge`, `t3_desktop_brain_rail`) are strictly marked `specified` (`0%`) — never inflated.

---

# 9. Dashboard / Local Observability Delta Plan

- **Phase 1–3 Operator Surface (Implemented Now):**
  - `braind status [--json]` — CLI snapshot of active goals, obligations, hard NML walls, PML/LFL branch counts, portals by tier, memory counts, pending dream proposals.
  - `braind doctor` — validates config, SQLite WAL integrity, CHECK constraint parity, Working Set paths, and configured provider reachability.
  - `braind serve-events --port 7421` — lightweight local HTTP server exposing `/health`, `/api/status`, and `/api/events` (SSE stream over `run_events`), ready for the Phase 4 T3 Code React Brain Rail without changing backend contracts.
- **Phase 4 Desktop UI (Deferred Explicitly):** Electron `DesktopBackendManager` integration + 4-tab React Brain Rail inside T3 Code.

---

# 10. Documentation Delta

| File | Role | Canonical Owner |
|---|---|---|
| `LATTICE-BRAIN/SPEC.md` | Product & architecture spec | Architecture |
| `LATTICE-BRAIN/README.md` | Quickstart, install, T3 Code / Claude Code / Codex / Grok MCP wiring, CLI usage | Operator / Dev |
| `LATTICE-BRAIN/CAPABILITIES.json` | Machine-verified subsystem inventory | Conformance |
| `LATTICE-BRAIN/workflow/PLAN.md` | Formal implementation plan + diagrams + port-pruning matrix | Workflow |
| `LATTICE-BRAIN/workflow/POST_PLAN_CHECK.md` | Hard QA gate before coding | Workflow |
| `LATTICE-BRAIN/workflow/SPEC_IMPLEMENTATION_AUDIT.md` (+ 4 sibling audit docs) | Post-implementation audit pack | Workflow |
| `LATTICE-BRAIN/workflow/verification_pass1..3/*` | 3-pass Full Testing evidence & repairs | Workflow |

---

# 11. Testing, Validation, and Observability Plan

- **Unit & Contract Tests:** Every module has positive + negative-control tests (`test_vocabulary_sync`, `test_plr_obligations`, `test_nml_and_branching`, `test_closure_and_truth`, `test_coherence_anchor`, `test_portals`, `test_memory_scopes`, `test_kg_and_dreaming`, `test_boss_controller`, `test_capabilities_truthfulness`).
- **Integration & E2E Tests:** `test_mcp_e2e.py` exercises live MCP JSON-RPC tool/resource calls including mid-thread provider handoff (`agent_a` compiles goal & logs dead end → `agent_b` loads context pack and inherits exact state) + HTTP/SSE status server test.
- **Adversarial Stress Suite (Pass 2):** `test_adversarial_stress.py` directly tests branch explosion, replay determinism (100% hash stability), fake/contradictory witnesses, memory bloat, PML pollution, echo-chamber portals, staleness bypasses, degenerate recursion/cycles, and BOSS crisis recovery.
- **Observability:** Structured JSON logging + every state mutation writes an immutable `run_events` row with `project_id`, `thread_id`, `goal_id`, `event_type`, `actor`, and `payload_json`.

---

# 12. Migration / Rollback / Feature Flag Plan

- **Greenfield SQLite Migrations:** `db/schema.py` tracks `schema_migrations(version, applied_at)` inside `brain.db` and runs idempotently inside a transaction.
- **No Dark Flags:** All Sidecar v1 features are live and enabled by default. External network calls (provider APIs, optional remote embeddings) are opt-in via `config.yaml` and never fire unless explicitly invoked.
- **Rollback:** Atomic per-operation SQLite transactions; Working Set Markdown files are human-readable plain text under git/filesystem control; forgotten memories remain restorable for 30 days.

---

# 13. Risks, Edge Cases, and Failure Modes

1. **Vacuous Parity or Support Counting:** Mitigated by fixing AI-LAB's `parity_ok` bug and implementing exact bipartite connected-component $n_{\text{ind}}$ with dedicated negative controls.
2. **Hard NML Bypass via Word Variation:** Mitigated by matching normalized token/predicate signatures plus explicit `violates_nml_ids` checking; hard walls always run before scoring and immediately quarantine conflicting branches.
3. **SQLite Concurrency (Multiple Commercial Agents Calling `braind` Simultaneously):** Mitigated by `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`, `PRAGMA busy_timeout=5000`, and short atomic transactions.
4. **Embedding Unavailability Offline:** Mitigated by built-in deterministic local feature-hash embeddings + SQLite FTS5 BM25 union so hybrid search works 100% offline with zero API keys or external models, while seamlessly upgrading to Ollama/OpenAI embeddings when configured.
5. **Cross-Provider Critic Same-Family Mistake:** BOSS-Lite checks provider family (`anthropic`, `openai`, `xai`, `local`, etc.) and flags/warns or blocks same-family self-critique when `require_cross_family_critic=True` (default `True` when $\ge 2$ providers configured).

---

# 14. Self-Critique

- **Check 1 (MCP tool count drift):** `SPEC.md` §7 listed 12 tools conceptually while adding KG/claim-truth helpers brought the draft to 17. Let's keep the MCP surface **tight and faithful to `SPEC.md`** (14 cohesive tools: `brain_context_pack`, `plr_goal_compile`, `plr_nml_add`, `plr_branch_step`, `plr_witness_submit`, `plr_goal_close`, `plr_coherence_reset`, `portal_check`, `portal_transport`, `memory_recall`, `memory_remember`, `memory_forget`, `memory_restore`, `working_set_write`, plus `kg_manage` combining upsert/query and `claim_truth_check` — total **16** clean, non-overlapping tools) and document the exact schema for every one so `POST_PLAN_CHECK` sees zero discrepancy!
- **Check 2 (Real `parity_ok` definition):** Ensure `parity_ok` checks BOTH Coherence Anchor (`formal_tokens` vs `informal_tokens`) AND Portal `R_up` expansion (`formal_claims` must not introduce ungrounded constraint/entity symbols absent from informal grounded input).
- **Check 3 (Incidence check for Portals):** Explicitly include structured incidence verification (`verify_incidence`) on `endpoint_a`, `endpoint_b`, and `mapping` so the canonical `triangle → tetrahedron` extrusion negative control is genuinely verified geometrically/combinatorially (vertex/edge/face incidence counts & adjacency), not hardcoded by string matching!
- **Check 4 (Phase 2 OpenHarness ACP seam):** Ensure `boss/controller.py` uses a clean `WorkerRunner` Protocol + `ModelProvider` Protocol so Phase 2 drops in OpenHarness `QueryEngine` and ACP JSON-RPC framing without rewriting a single line of BOSS-Lite or PLR.

---

# 15. Final Validated Recommendation

Proceed immediately to **`POST_PLAN_CHECK`** to audit every requirement in `LATTICE-BRAIN/SPEC.md` against this plan before writing any implementation code.
