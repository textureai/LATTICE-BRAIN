# LATTICE-BRAIN (`braind`)

**A local-first cognitive sidecar and guardrail ledger for AI coding and research agents.**

Modern AI agents (Claude, Codex/OpenAI, Grok, Gemini/Antigravity, Cursor, Ollama/SGLang) are brilliant in short bursts—but on hard, multi-turn engineering or research work they routinely drift, repeat the same broken fix four times, lose constraints when context compacts or when you switch models, hand-wave cross-domain analogies, and claim *"done!"* without proof.

**`LATTICE-BRAIN`** fixes this by moving the structured reasoning state **outside** the model into a single lightweight Python MCP sidecar (`braind`) backed by one SQLite WAL database (`~/.lattice-brain/brain.db`) and plain Markdown working-set files. Every provider you use shares the same obligation graph, standing Master Rules, project To-Do backlog, hard constraints, dead-end ledger, unforgeable verification gates, meta-control reflection loop, and scoped memory—with **zero external servers, Docker, or cloud dependencies**.

---

## What People Use It For

1. **Zero-Context-Loss Model Handoffs (e.g., Grok / Gemini → Codex / Claude)**
   Design architecture, lock hard constraints, and rule out dead ends with one model; type `/lattice-brain handoff`, open a fresh thread with a different model, and type `/lattice-brain takeover`. The second model inherits the exact active goal, open obligations, Master Rules, hard walls, dead ends, and decisions automatically—and renders a **Takeover Ingestion Card** confirming everything inherited with zero copy-pasting or manual IDs.
2. **Anti-Loop Debugging & Mid-Flight Goal Revision**
   Forces the agent to state the binding constraint and cheapest kill-test before editing code. Every falsified hypothesis is durably recorded as an **LFL dead end**, **MCL-Lite** reflects on failed trajectories to steer the next hypothesis toward an orthogonal strategy, and `/lattice-brain revise` structurally updates active goals/obligations mid-flight while preserving verified work and rendering a visual **Goal Revision Diff Card**.
3. **Unforgeable Verification, Code Staleness & Diff Guard**
   Single-sample LLM self-confidence is hard-capped at **`0.50`**, so an agent literally cannot pass the **`0.80` Publish Gate** on vibes alone. `plr_verify_command` runs the real test/build command inside `braind` itself, binds `git HEAD` + watched-file SHA-256 fingerprints, and automatically marks discharged obligations **`stale`** if watched code changes later. Multi-language **Claim-Truth** checks (Python AST + TypeScript/JS, Go, Rust) and **Diff Guard** (`braind check-diff` + optional git pre-commit hook) block silent exception swallowing, unchecked SQL writes, and Hard NML wall violations before commit.
4. **Standing Master Rules & Shared Project To-Do Backlog**
   Lock standing rules once (`/lattice-brain rule <rule>`) and they are automatically injected into the **indestructible Hard Floor** of `brain_context_pack` for every agent on every goal (removable conversationally via chat). Manage complex projects with a persistent User + Agent **Project To-Do Board** (`/lattice-brain todo`) shared across every model and thread.
5. **Honest Cross-Domain Architecture & Research Reasoning (Portals + Ratcheting)**
   Stress-tests analogies before transferring ideas across domains using structural incidence checks, pure-NumPy SVD fiber geometry, and bipartite anti-echo-chamber support counting (so five paraphrases of one source still count as $n_{\text{ind}} = 1$). Transferred claims are marked `candidate_evidence_only` until revalidated in the target domain and flip `stale` automatically if either endpoint changes.
6. **Interactive Visual Reasoning & Epistemic Cockpit**
   Renders zero-dependency interactive HTML cards inline (or in the browser via `braind serve-events`): **Goal Kickoff & Plan Card**, **Goal Revision Diff Card**, **Reasoning Tree-Grid + Timeline Scrubber** (explaining *why* each hypothesis was chosen), **Live Frontier HUD**, **Live Status Pulse**, **Takeover Card**, **Memory Snapshot**, **Project To-Do Board**, **Master Rules Card**, **Dreaming Review**, **Diff Guard**, **PR Epistemic Audit**, **Diagnostics**, and **`/lattice-brain help`**.
7. **Scoped Memory, Offline Semantic Recall & Portable PR Audits**
   Keep global personal rules (`scope="global"`), per-project architecture decisions (`scope="project"`), and thread scratchpads strictly isolated—with hybrid FTS5 + offline semantic embeddings (`local_onnx` / `ollama` / `local_hash`), verbatim `sha256` span-grounded bi-temporal Knowledge Graph facts, 30-day reversible `forget`/`restore`/`purge`, proposal-only Idle Dreaming with interactive approval, and SHA-256 portable bundle + GitHub PR Epistemic Audit exports.

---

## Architecture Overview

```mermaid
flowchart TB
    subgraph Clients["Any MCP-Capable Agent / Desktop Host"]
        Agents["T3 Code · Codex · Grok · Gemini/Antigravity · Cursor · Claude Code"]
        CLI["braind CLI (17 commands: init · setup-hosts · install-skills · doctor · status · todo · rules · check-diff · verify-cmd · export · dream · render-tree · serve-events ...)"]
    end

    subgraph Braind["LATTICE-BRAIN Sidecar (braind — Local Python Process)"]
        MCP["FastMCP Server (32 tools + 3 brain:// resources)"]
        PLR["PLR Engine\nObligation DAG · Refine & Revise · Hard NML Walls · 21-Op S_b · LFL Dead Ends · Proof Ladder · 0.80 Publish Gate"]
        MCL["MCL-Lite Meta-Controller\nFail-Closed Guards · Policy Lattice (min_sample=8) · Failure Observations · Reflect & Steer"]
        PORT["Portals & Coherence Anchor\nPure-NumPy SVD · Anti-Echo n_ind · Incidence · Real Form<=Inf Parity · Compaction Floor"]
        VER["Epistemic Verifiers\nMulti-Lang Claim-Truth (Py/TS/JS/Go/Rust) · Server-Executed Witnesses · Code Staleness · Diff Guard"]
        MEM["Scoped Memory, KG, To-Dos & Master Rules\nWorking Set MD · 4 Strict Scopes · Offline Embeddings · Bi-Temporal KG · Dream Review · Project To-Dos · Hard-Floor Master Rules"]
        BOSS["BOSS-Lite Controller & Portability\nDAG Order · Cross-Family Critic · Local Repair · S-Head Veto · SHA-256 Bundle & PR Audit Export"]
        VIZ["Observability & Visual Cockpit\n/tree · /current · /memory · /kickoff · /revise · /status · /takeover · /todo · /rules · /help · /dream · /panel/audit · /panel/diagnostics · SSE"]
    end

    subgraph Store["Local Persistence (~/.lattice-brain/)"]
        DB[("SQLite WAL (19 tables · 34 enum CHECK constraints · FTS5 + Semantic Vectors · Append-Only run_events)")]
        WS["Markdown Working Set (DECISIONS.md · DEAD_ENDS.md · OPEN_LOOPS.md)"]
    end

    Agents <-->|"MCP stdio"| MCP
    CLI --> Braind
    MCP --> PLR & MCL & PORT & VER & MEM & VIZ
    BOSS --> PLR & MCL & VER
    PLR & MCL & PORT & VER & MEM & VIZ --> DB
    MEM --> WS
```

---

## Core Capabilities

| Subsystem | What It Does |
|---|---|
| **PLR Obligation Engine** (`braind.plr.engine`) | Compiles typed obligation DAGs (rejecting empty graphs, cycles, and raw-code `eval` predicates), supports mid-flight sub-obligation refinement (`plr_obligation_refine`) and structural goal revision (`plr_goal_revise`), enforces **Hard NML walls** pre-scoring, tracks **LFL dead ends**, enforces `0.50` single-sample cap & `0.80` Publish Gate, and supports deterministic override + obligation-local repair. |
| **Epistemic Verifiers & Diff Guard** (`braind.verifiers.*`) | Multi-language **Claim-Truth** static checker (Python AST + TypeScript/JS, Go, Rust), unforgeable server-executed `plr_verify_command` witnesses bound to `git HEAD` + file SHA-256 fingerprints, automatic code-change staleness checks (`plr_check_staleness`), and Hard NML + Claim-Truth **Diff Guard** (`plr_check_diff`, `braind check-diff`, `braind install-hook`). |
| **MCL-Lite Meta-Controller** (`braind.plr.mcl`) | Captures bucketed `MetaControlState` signatures, enforces fail-closed `BossControlEnvelope` guards (never widens; falls back to `defer`), learns action utilities in SQLite (`mcl_telemetry`, `min_sample=8`), groups recurring failure signatures without leaking raw rejected text, and runs `reflect_and_steer` to pivot stagnant operators and steer the next hypothesis. |
| **Coherence Anchor & Compaction** (`braind.plr.coherence_anchor`) | Boring Sentence Seed, real **Parity Gate** (`Form <= Inf`), 4 Frozen Coherence Tests, geodesic demotion to LFL, and `Form → Diag → Inv → Inf` context compaction protecting the indestructible goal + Master Rules + Hard NML floor. |
| **Portals Engine** (`braind.portals.engine`) | Pure-NumPy SVD fiber geometry ($\Delta, I_{RE}$), exact bipartite connected-component anti-echo-chamber support counting ($n_{\text{ind}}$), golden-ratio hardness $H(n)$, structural incidence checking, scoped claim transport (`candidate_evidence_only`), automatic revision-hash staleness, and contradiction demotion. |
| **Scoped Memory, KG, To-Dos, Rules & Dreaming** (`braind.memory.*`) | Plain Markdown Working Set + strict `global|user|project|thread` DB scopes (no silent downgrade), verbatim `MAXIMUM` bookmarks, hybrid FTS5 + offline semantic embeddings (`local_onnx`/`ollama`/`local_hash`), 30-day forget/restore/purge tombstones + audit log, verbatim `sha256` span-grounded bi-temporal KG with contradiction flagging, shared **Project To-Dos** (`project_todos`), Hard-Floor **Master Agent Rules** (`master_rules`), and interactive proposal-only **Idle Dreaming Review** (`memory_dream_review`). |
| **BOSS-Lite Controller** (`braind.boss.*`) | In-process `WORKER → HARD NML → DETERMINISTIC VERIFIER → CROSS-FAMILY CRITIC` loop in topological DAG order, injecting active walls, LFL dead ends, and live MCL steering into every `TaskEnvelope`, with transport-blind OpenAI/Anthropic/Grok/Gemini/Ollama adapters and a clean `WorkerRunner` seam. |
| **Host Setup & Portability** (`braind.host_setup`, `braind.portability`) | One-command multi-host MCP wiring (`braind setup-hosts`) with automatic backups and live stdio MCP probe, plus SHA-256 verified portable JSON bundle export/import and GitHub PR-ready **Epistemic Audit** generation (`brain_export`, `braind export`/`import`). |
| **Visual Reasoning & Epistemic Cockpit** (`braind.observability.*`) | Zero-dependency interactive HTML views: Reasoning Tree-Grid + Timeline Scrubber (`/tree`), Live Frontier HUD (`/current`), Memory Snapshot (`/memory`), Goal Kickoff (`/kickoff`), Goal Revision Diff (`/revise`), Live Status Pulse (`/status`), Takeover Card (`/takeover`), Project To-Do Board (`/todo`), Master Rules Card (`/rules`), Guide & Command Reference (`/help`), Dream Review (`/dream`), PR Audit (`/panel/audit`), Diagnostics (`/panel/diagnostics`), and `/api/events?stream=1` SSE telemetry. |

---

## Quickstart

### 1. Install & Initialize

```bash
git clone https://github.com/textureai/LATTICE-BRAIN.git
cd LATTICE-BRAIN
pip install -e ".[dev]"

# Create ~/.lattice-brain/ (config.yaml, brain.db, working-set/)
braind init

# Wire MCP automatically into Claude, Codex, Grok, Cursor, Antigravity & Gemini CLI (with backups + live probe)
braind setup-hosts

# Install the zero-jargon `/lattice-brain` slash skill across all supported hosts
braind install-skills

# Verify SQLite WAL integrity, migrations, and all 34 enum CHECK constraints
braind doctor
```

### 2. Manual MCP Configuration (Optional)

If you prefer configuring a host manually instead of running `braind setup-hosts`, point your MCP client at the installed `braind` binary (use the full path from `which braind` for GUI apps like T3 Code or Cursor):

**JSON clients (Claude Code `~/.claude.json`, Cursor `~/.cursor/mcp.json`, Gemini/Antigravity `~/.gemini/config/mcp_config.json`):**

```json
{
  "mcpServers": {
    "lattice-brain": {
      "command": "braind",
      "args": ["mcp"]
    }
  }
}
```

**TOML clients (Codex `~/.codex/config.toml`, Grok `~/.grok/config.toml`):**

```toml
[mcp_servers.lattice-brain]
command = "braind"
args = ["mcp"]
startup_timeout_sec = 30
```

---

## Using `/lattice-brain` (No Jargon Required)

Once `braind install-skills` is run, you never have to type MCP tool names or IDs—just use plain-English subcommands in any chat thread:

| Command | What It Does |
|---|---|
| `/lattice-brain` or `/lattice-brain setup` | Asks 2–4 short plain-English questions (goal, hard no-gos, proof of done, design-first vs build-through), compiles the brain state, and renders the **Goal Kickoff & Plan Card**. |
| `/lattice-brain goal <description>` | Fast-path goal compilation with automatic **Goal Kickoff & Plan Card** showing understanding, ordered plan, minimal floor, cheapest kill-test, and Hard NML walls. |
| `/lattice-brain revise <revision>` | Structurally revises the active goal mid-flight (`plr_goal_revise`) while preserving verified work, and renders the **Goal Revision Diff Card** (`NEW`, `UPDATED`, `SUPERSEDED`, `RELAXED`, `UNCHANGED`). |
| `/lattice-brain todo` / `todo <item>` | Views the shared User + Agent **Project To-Do Board** or adds/updates/completes project backlog items across threads. |
| `/lattice-brain rules` / `rule <new rule>` | Views or adds standing **Master Agent Rules** injected into the Hard Floor for every goal (removable conversationally via chat). |
| `/lattice-brain handoff` | Logs dead ends, locks discovered constraints, writes handoff memory/checkpoint, and prints the 1-line resume command. |
| `/lattice-brain takeover` | Automatically loads the project's active/paused goal across threads (zero IDs needed), renders the **Takeover Ingestion Card**, and drives straight through remaining obligations. |
| `/lattice-brain debug <symptom>` | Kill-test-first anti-loop debugging backed by LFL dead-end tracking and MCL steering. |
| `/lattice-brain research <problem>` | Multi-round ratcheting loop with hypothesis rationales, mid-flight obligation refinement, and honest checkpoints. |
| `/lattice-brain reflect` | Runs `mcl_reflect_and_steer` over the goal's trajectory to drop stagnant operators and steer the next hypothesis. |
| `/lattice-brain portal <A> -> <B>` | Stress-tests a cross-domain analogy for structural incidence, anti-echo support, and safe claim transport. |
| `/lattice-brain tree` / `tree current` / `memory` | Renders the interactive **Reasoning Tree-Grid** scrubber, **Live Frontier HUD**, or **Memory Snapshot**. |
| `/lattice-brain status` | Renders the **Live Status & State Update Card** (recent `run_events`, latest verified wins, open blocker, MCL steering, and counts). |
| `/lattice-brain verify` | Runs multi-language Claim-Truth checks + server-executed `plr_verify_command` witnesses + Diff Guard + staleness-checked `0.80` Publish Gate closure. |
| `/lattice-brain check-diff [--staged]` | Scans `git diff` against active Hard NML walls and multi-language Claim-Truth rules, rendering the **Diff Guard Panel**. |
| `/lattice-brain dream [scan\|approve\|reject]` | Runs proposal-only Idle Dreaming and opens the interactive **Dreaming Review Panel**. |
| `/lattice-brain export` (or `audit`) | Generates a GitHub PR-ready **Epistemic Audit Summary**, HTML Audit Panel, and SHA-256 portable bundle. |
| `/lattice-brain diagnostics` | Inspects MCP host wiring, live stdio MCP probe, offline semantic embeddings, and SQLite WAL health. |
| `/lattice-brain help` | Renders an interactive **Guide & Command Reference Card** explaining everything LATTICE-BRAIN does with live store counts. |

---

## CLI & Local HTTP Telemetry

```bash
# Live summary counts across all 19 SQLite tables
braind status

# Manage shared project To-Dos and standing Master Rules from the terminal
braind todo --project my-project
braind todo "Add rate-limit stress test" --project my-project --priority high
braind rules
braind rules "Never mock the database in integration tests"

# Run unforgeable server-executed verification or Diff Guard (+ optional git pre-commit hook)
braind verify-cmd <goal_id> <obligation_id> -- pytest -q
braind check-diff --project my-project --staged
braind install-hook --project my-project

# Portable SHA-256 export/import & PR Epistemic Audit
braind export --project my-project --format markdown
braind import ./bundle.json

# Wire MCP hosts & rebuild offline semantic embeddings
braind setup-hosts
braind reindex-embeddings

# Export any interactive HTML cockpit view
braind render-tree --view tree      # also: current | memory | status | kickoff | revise | takeover | todo | rules | help

# Start local loopback HTTP + SSE telemetry & browser cockpit (default :7421)
braind serve-events --port 7421
# Health & JSON APIs:
#   GET  http://127.0.0.1:7421/health
#   GET  http://127.0.0.1:7421/api/status
#   GET  http://127.0.0.1:7421/api/events?stream=1
#   GET  http://127.0.0.1:7421/api/mcl?goal_id=<goal_id>
#   GET/POST /api/todo · /api/rules · /api/dream/review
# Interactive HTML Cockpit Views:
#   /tree · /current · /memory · /kickoff · /revise · /status · /takeover
#   /todo · /rules · /help · /dream · /panel/audit · /panel/diagnostics
```

## Provider Configuration (`~/.lattice-brain/config.yaml`)

For Mode B (**BOSS-Lite** direct orchestration or non-hash embeddings), `config.example.yaml` includes starter profiles for:
- **Anthropic Claude** (`ANTHROPIC_API_KEY`)
- **OpenAI** (`OPENAI_API_KEY`)
- **xAI Grok** (`XAI_API_KEY`)
- **Google Gemini** (`GEMINI_API_KEY`, OpenAI-compatible endpoint)
- **Local Ollama / vLLM / SGLang** (`http://localhost:11434/v1` or any custom OpenAI-compatible endpoint)

## Testing & Verification

```bash
PYTHONPATH=src pytest -v
```

All **65 unit, integration, MCP E2E, SQLite migration, epistemic guard, host-setup, portability, visualizer, truthfulness, and adversarial stress tests** run locally in seconds with zero network access required. See `CAPABILITIES.json` for an honest, test-enforced inventory of implemented vs. future roadmap subsystems (Phase 2 OpenHarness ACP bridge and Phase 4 native T3 Electron Brain Rail remain explicitly marked `specified / 0%`).
