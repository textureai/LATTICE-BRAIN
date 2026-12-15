# LATTICE-BRAIN — Standalone Reasoning, Portals & Memory Desktop App

> **Working Codename:** `LATTICE-BRAIN` (sidecar binary: `braind`)  
> **Status:** Architecture & Product Specification v1.0  
> **Product Boundary:** 100% standalone, local-first desktop product. Zero runtime dependency on `AI-LAB` infrastructure (no Postgres, Qdrant, MinIO, Temporal, NATS, or CTRL-LEAD sync). Any external or lab-hosted inference endpoint plugs in solely as a standard OpenAI- or Anthropic-compatible provider profile in `config.yaml`.

---

## 1. Product Vision & Problem Statement

Commercial coding and reasoning agents (Claude Code, OpenAI Codex, Grok Build, Gemini, local SGLang/Ollama models) are fast and capable tool-users, but they all suffer from the same structural failure modes on hard work:

1. **Searching before constraining** — jumping into plausible solutions without compiling hard walls or falsification tests.
2. **Single-track tunnel vision** — committing to the first explanation and silently retrying dead ends after compaction or model switches.
3. **Fake certainty & vacuous closure** — declaring "done" after a single uncorroborated pass or skipped/empty verification checks.
4. **Shallow analogies** — transferring patterns across domains by surface similarity instead of checked structural equivalence.
5. **Amnesic / flat memory** — losing decisions, contradictions, and why past approaches failed across sessions and providers.

**LATTICE-BRAIN** packages the cognitive innovations distilled from Predictive Lattice Reasoning (**PLR**), **Portal Theory**, **Coherence Anchor**, **BOSS** role-separated supervision, and **2-Tier Scoped + Bi-Temporal Graph Memory** into a **simple, zero-infra local desktop product** that guides *any* commercial or local agent.

---

## 2. Core Architecture (Two Local Processes, Standard Protocols)

We combine three proven layers instead of rebuilding infrastructure:

| Layer | Technology | Role |
|---|---|---|
| **Desktop Shell & Commercial Agent Host** | **[T3 Code](https://github.com/pingdotgg/t3code)** (MIT, Electron + React + Effect-TS) | Windows, threads, Git worktrees, hidden-ref workspace checkpoints, diffs/PRs, mid-thread provider switching, native commercial CLI drivers (Claude Code, Codex, Grok Build, OpenCode), and strict ACP client (`@t3tools/provider-acp`) with MCP-over-ACP bridging. |
| **Raw-Model Tool Harness** | **[OpenHarness](https://github.com/HKUDS/OpenHarness)** (MIT, Python) | Single-loop `QueryEngine`, 43+ tools, `PreToolUse`/`PostToolUse` hooks, permission rules, MCP client, subagent coordinator, and multi-provider API profiles (Anthropic, OpenAI, xAI/Grok, Gemini, Ollama, vLLM, SGLang, or any OpenAI-compatible endpoint). |
| **Reasoning & Memory Sidecar** | **`braind`** (Python 3.12 + single SQLite DB) | Owns PLR Obligation Graphs, PML/NML/LFL manifolds, Branching, Portals, Coherence Anchor, Claim-Truth verification, BOSS-Lite controller, and 2-Tier Memory. |

```mermaid
flowchart TB
    subgraph Desktop["T3 Code Desktop (Electron + React)"]
        ThreadUI["Threads · Diffs · Worktrees · Checkpoints"]
        BrainRail["Brain Rail (Phase 4)\nObligations · NML · Branches · Portals · Memory"]
    end

    subgraph T3Server["T3 Server (Node / Effect-TS)"]
        EventOrch["Event-Sourced Thread Engine"]
        Commercial["Commercial CLI Providers\n(Claude Code · Codex · Grok · OpenCode)"]
        ACPClient["@t3tools/provider-acp"]
    end

    subgraph Sidecar["braind (Single Local Python Sidecar)"]
        MCPSrv["MCP Server (Mode A — Phase 1)\nstdio / Streamable HTTP"]
        ACPSrv["ACP Server (Mode B — Phase 2)\nStrict ACP JSON-RPC"]
        BOSS["BOSS-Lite Controller\nPLANNER → WORKER → VERIFIER → CRITIC"]
        PLR["PLR + Portals + Coherence Anchor"]
        Mem["2-Tier Scoped + Bi-Temporal Memory"]
        OH["OpenHarness QueryEngine + Tools"]
    end

    subgraph Models["Model APIs (Provider Profiles)"]
        Cloud["OpenAI · Anthropic · xAI/Grok · Gemini · OpenRouter"]
        Local["Ollama · LM Studio · vLLM · SGLang · Optional Lab API"]
    end

    subgraph Disk["Local Storage (~/.lattice-brain/)"]
        SQLite[("brain.db\nSQLite WAL + FTS5 + sqlite-vec")]
        Markdown["Working Set Markdown\nMEMORY.md · DECISIONS.md · DEAD_ENDS.md · OPEN_LOOPS.md"]
    end

    ThreadUI <--> EventOrch
    BrainRail <-->|Local WS/SSE| Sidecar
    EventOrch <--> Commercial
    EventOrch <--> ACPClient
    Commercial <-->|MCP| MCPSrv
    ACPClient <-->|ACP| ACPSrv
    MCPSrv --> PLR
    MCPSrv --> Mem
    ACPSrv --> BOSS
    BOSS --> PLR
    BOSS --> Mem
    BOSS --> OH
    OH --> Cloud
    OH --> Local
    PLR <--> SQLite
    Mem <--> SQLite
    Mem <--> Markdown
```

### Design Invariants
1. **Sidecar-First (Zero Fork Lock-In):** Phases 1–3 work against **unmodified stock T3 Code** (and standalone Claude Code / Codex / Grok CLI) purely over **MCP** and **ACP**. T3 Code UI customization happens only in Phase 4.
2. **One Process, One DB, One Vocabulary:** `braind` is a single Python process over one SQLite file (`brain.db`). Every enum lives once in `braind/constants.py`, which mechanically generates both Pydantic types and SQLite `CHECK` constraints.
3. **No Vendor Hacks:** Commercial agents interact only through MCP tools/resources; T3 Code interacts only through ACP + local WebSocket telemetry.
4. **No Dark-Shipped Bloat:** Every implemented module is active, wired, and guarded by positive + negative-control tests.

---

## 3. Cognitive Invariants (Non-Negotiable Epistemic Rules)

Every tool, verifier, and BOSS transition in `braind` enforces these hard rules in code — never by prompt suggestion alone:

1. **Constrain Before Searching:** A goal cannot enter active derivation/execution without a non-empty, validated `ObligationGraph` (or explicit quick-mode bypass logged as unverified). Empty obligation graphs fail compilation (`EMPTY_OBLIGATION_GRAPH`).
2. **Hard NML Is a Wall, Not a Penalty:** Any branch, plan, or proposal violating a `hard` NML exclusion is dropped **before** scoring. No novelty or reward bonus can outvote a hard wall. If zero candidates survive, return `NO_PATH` naming the blocking walls.
3. **Strict Evidence Hierarchy & Single-Sample Cap:**
   - `deterministic_compute` (`1.00`) > `formal_closure` (`max(0.85, completeness)`) > `self_consistency` (`min(0.50 + 0.50 * agreement, 0.95)`) > `single_sample` (`<= 0.50`).
   - A single uncorroborated LLM pass is **hard-capped at `0.50`** and rejected by the Publish Gate (`theta_publish = 0.80`).
4. **Positive Evidence Rule (Anti-Vacuity):** Absence of errors, skipped tests, or an empty check list yields `unverifiable`, **never** `verified`. Every verdict is strictly tri-state: `verified | falsified | unverifiable`.
5. **No Self-Certification:** An agent/worker cannot mark an obligation `discharged` merely by declaring completion. Discharge requires a validated, non-empty `Witness` matching the obligation's declared `SatisfactionSpec` (and in BOSS-Lite mode, independent verification).
6. **Preserve Contradictions & Dead Ends:** Contradicted or pruned branches move to **LFL** (`latent_fragment`), never silently deleted, so future turns and switched providers cannot repeat dead ends.
7. **Deterministic Overrides Intuition:** When exact code execution, test output, or computation contradicts agreeing LLM branches, `braind` attaches a `counterexample` witness to the refuted branch and supersedes it.
8. **Honest 4-Way Closure:** Every tracked goal closes in exactly one of:
   - `verified_conclusion` (all mandatory obligations discharged, hard NML = 0, confidence >= `0.80`)
   - `derived_contradiction` (validated counterexample/contradiction witness)
   - `no_path` (all candidates hard-blocked by named NML walls)
   - `honest_incomplete_checkpoint` (best unverified candidate + exact missing obligations + next reproducible intervention with starting condition, change, observable result, baseline, and kill condition).

---

## 4. Operating Modes

### Mode A — Guided Commercial Agent (MCP Sidecar — Phase 1)
Works immediately with **stock T3 Code**, **Claude Code**, **OpenAI Codex**, **Grok Build**, or any MCP-capable client.

- **Pre-turn grounding:** Agent reads `brain://context/active` (or calls `brain_context_pack`) to receive bounded Working Set files, active hard NML walls, open obligations, LFL dead-ends already tried, and `CONFIRMED`/`STRONG` portals.
- **Structured reasoning via MCP tools:** Commercial agent calls `plr_*`, `portal_*`, and `memory_*` tools. `braind` validates payloads, enforces NML filtering, tracks proof status, runs deterministic verification helpers, and persists state in SQLite.
- **Seamless mid-thread model handoff:** Because reasoning state lives in `braind` keyed by `(project_id, thread_id)`, switching mid-thread in T3 Code from Claude Code to Codex or Grok preserves the exact Obligation Graph, hard walls, and dead-end history.

### Mode B — BOSS-Lite Multi-Model Controller (ACP Provider — Phase 2)
Registers `braind acp` as a native ACP provider inside T3 Code (`@t3tools/provider-acp`) backed by **OpenHarness**.

- **Role separation with cross-provider verification:**
  1. `PLANNER` — classifies binding constraint, compiles `ObligationGraph`, populates hard NML walls, finds minimal floor, schedules cheapest disconfirming test first.
  2. `WORKER` — executes one obligation inside OpenHarness (`QueryEngine` + tools + permission hooks) given a strict **Task Envelope** (target obligation + hard NML walls + LFL dead ends + scoped memory). Never receives raw full-history bloat.
  3. `VERIFIER` — deterministic first (shell tests, build/lint, `claim_truth_lint`, exact Python check). Fails closed as `unverifiable` on tool/runner error.
  4. `CRITIC` — uses a **different model family** from `WORKER` by default (configurable in `config.yaml`) to audit obligation satisfaction, NML compliance, and Parity (`Form <= Inf`).
- **Obligation-local repair:** On failure, BOSS-Lite records the attempt in LFL, invalidates *only* the failed obligation and its dependents (preserving already-discharged sibling obligations), and retries up to `max_repairs` before emitting an `honest_incomplete_checkpoint`.
- **Crisis veto & Coherence Anchor (`S-Head`):** If rejection rate > `50%`, mode oscillation > `0.40`, or hard NML proximity triggers, BOSS-Lite suspends writes and executes Boring Sentence Seed re-anchoring before resuming.

---

## 5. Subsystem Specifications

### 5.1 PLR Engine (Obligations, Three Manifolds, Branching, Proof Ladder)

#### Canonical Vocabularies (`braind/constants.py`)
- **Binding constraint classes:** `physical_math | missing_knowledge | engineering_representation | coordination_incentive | inherited_habit`
- **Obligation kinds:** `root | and | or | ordered | conditional | invariant | negative | maintenance | leaf`
- **Obligation statuses:** `declared | eligible | resolving | blocked | candidate_satisfied | discharged | contradicted | superseded | waived`
- **Proof status ladder (monotonic):** `unverified (0.0) → partial (0.3) → structurally_valid (0.4) → constraint_valid (0.5) → witness_supported (0.7) → verified (0.9) → replay_verified (1.0)` (terminal negative: `contradicted | failed`)
- **Manifolds:** `pml` (active corroborated), `nml` (hard/soft forbidden walls), `lfl` (demoted/dead-end negative-space memory)
- **Tri-state verdict:** `verified | falsified | unverifiable`
- **Confidence basis:** `deterministic_compute | formal_closure | self_consistency | single_sample`
- **Terminal outcomes:** `verified_conclusion | derived_contradiction | no_path | honest_incomplete_checkpoint`
- **20-Operator Algebra (tagged on branch steps):**
  - Directional: `FORWARD`, `INVERSE`, `COMPOSITION`, `CONTRAPOSITIVE`
  - Subtractive/Boundary: `CONSTRAINT`, `LIMIT`, `BIFURCATION`
  - Structural/Representation: `NORMALIZATION`, `DIMENSIONAL_REDUCTION`, `INVARIANT`, `SYMMETRY`, `DUALITY`, `ANALOGY`
  - Closure/Completeness: `LOOP_CLOSURE`, `FIXED_POINT`, `CONTRACTION`, `EXHAUSTION`, `DIAGONALIZATION`, `GENERATING_FUNCTION`, `RECURSIVE_DECOMPOSITION`
  - Escape valve: `COMPUTE`

#### Satisfaction Predicates (Safe, Typed — Zero `eval`)
Mirrors `AI-LAB/lib/plr_obligations/satisfaction.py` (`INV-006`):
- Satisfaction predicates are typed JSON structures (`evidence_requirement`, `all_of`, `any_of`, `negative`, `registered_verifier`), **never** raw Python/shell strings (`expr`, `code`, `eval` keys are rejected by Pydantic validation).
- `EvidenceRequirement` specifies `witness_kind`, `min_validated >= 1`, `min_confidence`, `independence_group` (so two checks from the same source count once), and optional `freshness_max_age_seconds`.

#### Branch Scoring & Dominance Pruning
- Hard NML filter runs **first** — violating candidates are rejected with `HARD_NML_VIOLATED`.
- Master branch score:
  \[
  S_b = 1.0\,C + 0.8\,I + 0.6\,N + 0.8\,E + 0.5\,F + 0.5\,R + 0.4\,V - 0.4\,K - 1.0\,X
  \]
- Dominance rule: $B_1$ dominates $B_2$ iff $C_1 \ge C_2 \land X_1 \le X_2 \land K_1 \le K_2 \land (I_1 > I_2 \lor E_1 > E_2)$.
- Bounded caps (`bounded_strict`): max depth `6` before checkpointing, max `2` child forks per expansion, structural deduplication, cycle rejection.

---

### 5.2 Portal Engine (Phase 3 — Cross-Domain Bridges)

Strictly separates geometric discovery from semantic transport (never conflating them):

1. **Structured Endpoints (`A` and `B`):** Explicit `elements`, typed `relations`, `conditions`, `scope`, and assertion origin (`observation | formal_input | derived_with_evidence | unverified_hypothesis`). Bare labels are rejected.
2. **Relation Kind (Strict):** `equivalence | embedding | projection | construction | functional_correspondence | shared_model` (`isomorphism` requires verified bidirectional invertibility).
3. **4 Frozen Coherence Tests (ALL 4 required):**
   - **Bidirectional** ($A \to B$ and $B \to A$; rejects one-way analogies)
   - **Constraints** (governing constraint signatures align)
   - **Explanatory** (`structural | functional | physical_constraint` — rejects `coincidence | linguistic_accident | surface`)
   - **Novel Insight** (at least one non-trivial testable prediction; rejects tautologies)
4. **Parity Gate:** $\text{Info}(\text{Formal}) \le \text{Info}(\text{Informal Grounded})$ — drops confabulated formal precision.
5. **Anti-Echo-Chamber Independent Support ($n_{\text{ind}}$) & Hardness $H(n)$:**
   - Computed as connected components of the bipartite graph `(independence_group, source_artifact_id)` — five paraphrases from one source yield $n_{\text{ind}} = 1$.
   - $H(n) = 0$ for $n < 3$, else $1 - \varphi^{-(n-2)}$ where $\varphi = (1+\sqrt{5})/2$.
   - Status tiers: `rejected` ($n < 3$ or $I_{RE} < 0.05$), `provisional` ($n \in [3,4]$), `confirmed` ($n \in [5,7]$), `strong` ($n \ge 8 \land I_{RE} \ge 0.20 \land H(n) \ge 0.90$).
6. **Scoped Claim-Dependency Transport & Staleness:**
   - Transferring claim $c_A \mapsto c_B$ requires **every** dependency in $\text{Deps}(c_A)$ to be in `covered_checked`, current, and direction-supported.
   - Any edit to endpoint $A$, endpoint $B$, or supporting evidence increments revision and immediately marks the portal **`stale`** (blocked from transport until revalidated).
   - Crossing a portal produces **candidate evidence only** — target-domain revalidation is mandatory before discharging any target obligation.

---

### 5.3 Coherence Anchor & Formalism-Safe Compaction

Extracted from `AI-LAB/lib/coherence_anchor/`:
- **Triggers:** Overlinking (`rejection_rate > 0.50`), repeated NML hits / dead-end oscillation, or manual operator trigger (`"Boring Anchor Reset"`).
- **Procedure:**
  1. Select shortest, minimally inferential **Boring Sentence Seed** $S$ ranked strictly `explicit_user > observation > memory > inference` (fallback: context tautology).
  2. Geodesic propagation outward from $G = \{S\}$ one logical/semantic step at a time, accepting candidate $c$ iff $R_\downarrow$ structural similarity passes, $R_\uparrow$ Parity holds, and all 4 Coherence Tests pass.
  3. Demote all prior claims outside $G$ to LFL (`unverified`).
- **Context Compaction Truncation Order:** Strictly `Form → Diag → Inv → Inf`. Task goal, active obligations, and hard NML walls form an **indestructible hard floor**. Never compact mid-formalism.

---

### 5.4 2-Tier Scoped Memory + Bi-Temporal KG + Idle Dreaming-Lite

- **Scopes:** `global | user | project | thread` (strict required IDs per scope; missing IDs return typed errors, never silent downgrades to `global`).
- **Tier 1 — Inspectable Markdown Working Set (Always ON, Phase 1):**
  - Files on disk are source of truth: `MEMORY.md`, `DECISIONS.md`, `DEAD_ENDS.md`, `OPEN_LOOPS.md` under `~/.lattice-brain/working-set/global/` and `<project>/.brain/` (or `~/.lattice-brain/working-set/projects/<id>/`).
  - Verbatim bookmarks (`preservation_level = MAXIMUM`) never compress.
  - **Natural-Use Application Rules (from AI-LAB §7):** Injected context forbids meta-commentary phrases (*"Based on your memories..."*, *"I recall..."*, *"Your profile indicates..."*).
- **Tier 2 — SQLite Hybrid Search + Bi-Temporal KG (Phase 1 hybrid search; Phase 3 bi-temporal KG):**
  - Hybrid union recall over SQLite `FTS5` (BM25) + `sqlite-vec` (local embeddings via ONNX/Ollama or configured provider), deduped by `memory_id` with scope attribution.
  - **Forget Semantics:** 30-day soft tombstone (`state = deleted_pending`, `delete_after = now + 30d`), immediately excluded from retrieval, restorable within 30 days, audited in `memory_deletions`, purged after TTL.
  - **Bi-Temporal KG (Phase 3):** Entities and edges carry `valid_time_start`, `valid_time_end`, `recorded_at`, `superseded_by_edge_id`, and **mandatory verbatim excerpt + `sha256` hash** verified against source text (ungrounded triples are dropped with `EVIDENCE_SPAN_MISMATCH`). Conflicting functional predicates emit `contradiction_boundary` proposals rather than silently overwriting history.
- **Idle Dreaming-Lite (Phase 3):**
  - Runs on manual trigger or local idle schedule (zero external server).
  - Read-only snapshot scan over completed threads → proposes new durable memories, contradiction boundaries, and candidate cross-project Portals into `dream_proposals`.
  - **Never auto-mutates canonical memory** without meeting positive evidence thresholds or explicit user approval.

---

## 6. Local Storage Schema (`brain.db` — 10 Core Tables)

All `CHECK` constraints are generated programmatically from `braind/constants.py` at migration time.

| # | Table | Purpose |
|---|---|---|
| 1 | `run_events` | Append-only event log (turns, tool calls, verdicts, dead ends, resets, BOSS delegations). Single source of truth for replay and UI streaming. |
| 2 | `goals` | Problem statement, `(project_id, thread_id)`, binding constraint class, minimal floor, publish threshold (`0.80`), terminal outcome, active revision. |
| 3 | `obligations` + `obligation_edges` | Typed obligation DAG with satisfaction spec JSON, falsification condition, monotonic `proof_status`, and obligation-local dependency edges. |
| 4 | `branches` | Competing reasoning paths (`pml | lfl`), 20-operator trace, $S_b$ score breakdown, dominance pointer, structural signature hash. |
| 5 | `nml_walls` | Hard and soft exclusions (`severity IN ('hard','soft')`), scope, provenance, active flag. |
| 6 | `witnesses` | Non-vacuous evidence records (`witness_kind`, `verdict IN ('verified','falsified','unverifiable')`, `confidence`, `confidence_basis`, `independence_group`, `source_artifact_id`, payload JSON, `sha256`). |
| 7 | `portals` + `portal_supports` | Endpoints `A/B` (structured JSON + revision hashes), middle `M`, relation kind, covered/unmatched IDs, 4-test results, $I_{RE}$, $\Delta$, $n_{\text{ind}}$, $H(n)$, lifecycle status, bipartite support rows. |
| 8 | `memory_items` + `memory_deletions` (+ `memory_fts`, `memory_vec`) | Scoped memories, bookmarks, importance/compression-resistance, 30-day tombstone audit log, FTS5 + `sqlite-vec` indexes. |
| 9 | `kg_entities` + `kg_edges` | Bi-temporal facts, canonical entity aliases, verbatim excerpt + `text_hash`, `superseded_by_edge_id`. |
| 10 | `dream_proposals` | Pending idle-consolidation proposals (memories, contradictions, candidate portals) with review status (`pending | approved | rejected | stale`). |

---

## 7. MCP Tool & Resource Contract (Mode A — Phase 1)

`braind mcp` exposes a tight, ergonomic surface designed so commercial agents use it reliably without tool bloat (**12 tools + 3 resources**):

### Resources
- `brain://context/active?project=<id>&thread=<id>` — Bounded pre-turn briefing (Working Set + Hard NML Walls + Open Obligations + LFL Dead Ends + Confirmed/Strong Portals + §7 natural-use instruction).
- `brain://goal/<goal_id>/state` — Full Obligation Graph, Proof Ladder status, active branches, and missing evidence.
- `brain://working-set/<scope>` — Live Markdown Working Set files.

### Tools
| Tool | Purpose & Enforced Invariant |
|---|---|
| `brain_context_pack` | Assembles bounded pre-turn context pack (for agents that prefer tool calls over MCP resources). |
| `plr_goal_compile` | Compiles a goal into binding constraint, minimal floor, hard NML walls, cheapest kill-test, and typed `ObligationGraph`. Rejects empty graphs or raw-code predicates. |
| `plr_nml_add` | Adds a hard or soft NML wall (`hard` immediately invalidates conflicting active branches). |
| `plr_branch_step` | Creates/forks/scores a derivation branch with an explicit 20-operator tag, runs **hard NML pre-filter**, checks dominance, and records dead ends to LFL. |
| `plr_witness_submit` | Submits typed evidence for an obligation; enforces non-vacuity, independence groups, single-sample `0.50` cap, and runs deterministic check hooks (`claim_truth_lint`, command exit verification) when applicable. |
| `plr_goal_close` | Evaluates the Publish Gate (`theta = 0.80`, hard NML = `0`, all mandatory obligations discharged). Refuses `verified_conclusion` when criteria fail and returns a structured `honest_incomplete_checkpoint`. |
| `plr_coherence_reset` | Runs Coherence Anchor (Boring Sentence Seed + Geodesic Propagation + 4 Coherence Tests) and demotes ungrounded claims to LFL. |
| `portal_check` *(Phase 3)* | Evaluates a candidate cross-domain bridge (`A ↔ M ↔ B`): 4 Coherence Tests, Parity Gate, bipartite $n_{\text{ind}}$, $H(n)$, coverage boundaries, and claim-dependency transport eligibility. |
| `memory_recall` | Scoped hybrid search (`FTS5 + sqlite-vec`) across `thread | project | user | global` (plus bi-temporal `as_of` in Phase 3). Excludes tombstoned items. |
| `memory_remember` | Writes a scoped memory item or verbatim bookmark; enforces required scope IDs (never silently downgrades to `global`). |
| `memory_forget` / `memory_restore` | Soft-deletes with 30-day tombstone + audit row, or restores within 30 days. |
| `working_set_write` | Appends/updates structured entries in `MEMORY.md`, `DECISIONS.md`, `DEAD_ENDS.md`, or `OPEN_LOOPS.md` and syncs the derived SQLite index. |

---

## 8. Provider Configuration (`~/.lattice-brain/config.yaml`)

Standalone and provider-agnostic. Any local server or external lab endpoint uses the same standard OpenAI/Anthropic profile schema:

```yaml
storage:
  db_path: ~/.lattice-brain/brain.db
  working_set_root: ~/.lattice-brain/working-set

embeddings:
  provider: local_onnx   # or: ollama | openai
  model: nomic-embed-text-v1.5

providers:
  claude:
    api_format: anthropic
    base_url: https://api.anthropic.com
    api_key_env: ANTHROPIC_API_KEY
    default_model: claude-sonnet-4-6
  openai:
    api_format: openai
    base_url: https://api.openai.com/v1
    api_key_env: OPENAI_API_KEY
    default_model: gpt-5.4
  grok:
    api_format: openai
    base_url: https://api.x.ai/v1
    api_key_env: XAI_API_KEY
    default_model: grok-4
  local_ollama:
    api_format: openai
    base_url: http://localhost:11434/v1
    api_key_env: OLLAMA_API_KEY
    default_model: qwen3-coder:32b
  # Optional: any external OpenAI-compatible server (including a personal lab gateway)
  custom_lab_api:
    api_format: openai
    base_url: http://10.0.0.60:8000/v1
    api_key_env: CUSTOM_LAB_API_KEY
    default_model: auto

boss_roles:
  planner:  { provider: claude,       model: claude-opus-4-6 }
  worker:   { provider: claude,       model: claude-sonnet-4-6 }
  critic:   { provider: openai,       model: gpt-5.4 }         # Different family from worker
  triage:   { provider: local_ollama, model: qwen3-coder:32b }
```

---

## 9. Roadmap & Phase Exit Gates

| Phase | Deliverable | Exit Gate (Positive + Negative Controls) |
|---|---|---|
| **Phase 1 — `braind` Sidecar + MCP (Now)** | Standalone Python package, 10-table SQLite + FTS5/`sqlite-vec`, Markdown Working Set, PLR Obligations + NML/PML/LFL + Branching + Coherence Anchor + `claim_truth_lint` + `braind mcp` (stdio & HTTP). | Stock T3 Code / Claude Code / Codex / Grok session compiles obligations, rejects hard-NML plans, preserves dead ends across mid-thread provider switch, rejects empty/unexecuted closure, passes all negative-control tests. |
| **Phase 2 — BOSS-Lite + OpenHarness ACP** | Embed OpenHarness `QueryEngine` + provider profiles; implement BOSS-Lite (`PLANNER → WORKER → VERIFIER → CRITIC`); expose `braind acp` for T3 Code `@t3tools/provider-acp`. | End-to-end multi-model coding & analysis runs inside T3 Code with cross-provider critique, deterministic test verification, obligation-local repair, and T3 Git-checkpoint rollback. |
| **Phase 3 — Portals + Bi-Temporal KG + Idle Dreaming-Lite** | Fiber geometry ($\Delta, I_{RE}, n_{\text{ind}}, H(n)$), meet-in-the-middle correspondence bridges, staleness invalidation, verbatim-hashed bi-temporal KG, proposal-only Idle Dreaming. | Echo-chamber paraphrases collapse to $n_{\text{ind}}=1$; `triangle → tetrahedron` extrusion fails incidence; edited endpoint invalidates portal to `stale`; ungrounded KG triple dropped; dreaming never mutates canonical memory unapproved. |
| **Phase 4 — T3 Code Desktop Packaging + Brain Rail UI** | Electron supervision of `braind` via T3 `DesktopBackendManager`, 4-tab Brain Rail React panel (Reasoning / BOSS / Portals / Memory) over local WS/SSE, packaged macOS `.dmg`. | One-click desktop app install; live obligation/NML/portal/memory inspection; one-click hard-wall pin and Boring Anchor Reset from UI. |

---

## 10. Verification & Negative-Control Matrix (Mandatory Enforcers)

Every core claim in this spec must be backed by both a **positive test** and a **negative-control test** in `tests/`:

| Invariant | Negative Control (Must Fail / Reject) |
|---|---|
| Empty obligation graph | `plr_goal_compile` with zero leaves raises `EMPTY_OBLIGATION_GRAPH`. |
| Safe satisfaction predicates | Predicate containing `expr`/`code`/`eval` string raises validation error. |
| Hard NML is a wall | Candidate with max novelty/explanatory score violating a hard NML wall is dropped (`HARD_NML_VIOLATED`), never merely penalized. |
| Single-sample cap | Uncorroborated `single_sample` witness attempting `confidence=0.95` is clamped/rejected (`<= 0.50`) and fails `plr_goal_close`. |
| Positive evidence (anti-vacuity) | Empty witness list or errored command returns `unverifiable` and blocks `discharged`. |
| No echo-chamber support | 5 witnesses sharing one `source_artifact_id` compute $n_{\text{ind}} = 1$, `status = rejected`. |
| Portal negative example | Extrusion map for `triangle → tetrahedron` fails incidence check and rejects. |
| Portal staleness | Editing endpoint $A$ flips a `strong` portal to `stale` and blocks `portal_transport`. |
| Memory scope strictness | `memory_remember(scope="project")` without `project_id` returns `PROJECT_REQUIRED` (never silently saves to `global`). |
| Forget tombstones | Forgotten memory immediately disappears from `memory_recall`, remains restorable within 30 days, and writes an audit row. |
| Vocabulary lockstep | Conformance test verifies every SQLite `CHECK` constraint matches `braind/constants.py` tuples exactly. |
