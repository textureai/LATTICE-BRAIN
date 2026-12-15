# LATTICE-BRAIN (`braind`)

**A local-first cognitive sidecar and guardrail ledger for AI coding and research agents.**

Modern AI agents (Claude, Codex/OpenAI, Grok, Gemini/Antigravity, Cursor, Ollama/SGLang) are brilliant in short bursts—but on hard, multi-turn engineering or research work they routinely drift, repeat the same broken fix four times, lose constraints when context compacts or when you switch models, hand-wave cross-domain analogies, and claim *"done!"* without proof.

**`LATTICE-BRAIN`** fixes this by moving the structured reasoning state **outside** the model into a single lightweight Python MCP sidecar (`braind`) backed by one SQLite WAL database (`~/.lattice-brain/brain.db`) and plain Markdown working-set files. Every provider you use shares the same obligation graph, hard constraints, dead-end ledger, verification gates, meta-control reflection loop, and scoped memory—with **zero external servers, Docker, or cloud dependencies**.

---

## What People Use It For

1. **Zero-Context-Loss Model Handoffs (e.g., Grok / Gemini → Codex / Claude)**
   Design architecture, lock hard constraints, and rule out dead ends with one model; type `/lattice-brain handoff`, open a fresh thread with a different model, and type `/lattice-brain takeover`. The second model inherits the exact active goal, open obligations, hard walls, dead ends, and decisions automatically—no copy-pasting transcripts or manual IDs.
2. **Anti-Loop Debugging**
   Forces the agent to state the binding constraint and cheapest kill-test before editing code. Every falsified hypothesis is durably recorded as an **LFL dead end**, and **MCL-Lite** reflects on failed trajectories to steer the next hypothesis toward a genuinely different strategy instead of retrying broken patches.
3. **Blocking "Fake Success" & Unverified Claims**
   Single-sample LLM self-confidence is hard-capped at **`0.50`**, so an agent literally cannot pass the **`0.80` Publish Gate** on vibes alone—it must submit deterministic test output or corroborated independent witnesses. Built-in **Claim-Truth AST verification** catches silent `except` blocks returning `True` and guarded SQL `UPDATE`/`DELETE` calls that ignore `rowcount`.
4. **Honest Cross-Domain Architecture & Research Reasoning (Portals + Ratcheting)**
   Stress-tests analogies before transferring ideas across domains using structural incidence checks, pure-NumPy SVD fiber geometry, and bipartite anti-echo-chamber support counting (so five paraphrases of one source still count as $n_{\text{ind}} = 1$). Transferred claims are marked `candidate_evidence_only` until revalidated in the target domain and flip `stale` automatically if either endpoint changes.
5. **Visual Reasoning & Memory Cockpit**
   Renders zero-dependency interactive HTML views of your live reasoning tree, *why* each hypothesis was chosen, LFL dead ends, portals, active frontier HUD, and scoped memory snapshots (`braind render-tree` or `GET /tree`).
6. **Scoped Cross-Project Memory That Doesn't Bleed**
   Keep global personal rules (`scope="global"`), per-project architecture decisions (`scope="project"`), and thread scratchpads strictly isolated—with hybrid FTS5 + vector recall, verbatim `sha256` span-grounded bi-temporal Knowledge Graph facts, 30-day reversible `forget`/`restore`/`purge`, and proposal-only Idle Dreaming.

---

## Architecture Overview

```mermaid
flowchart TB
    subgraph Clients["Any MCP-Capable Agent / Desktop Host"]
        Agents["T3 Code · Codex · Grok · Gemini/Antigravity · Cursor · Claude Code"]
        CLI["braind CLI (init · install-skills · doctor · status · render-tree · dream · serve-events)"]
    end

    subgraph Braind["LATTICE-BRAIN Sidecar (braind — Local Python Process)"]
        MCP["FastMCP Server (23 tools + 3 brain:// resources)"]
        PLR["PLR Engine\nObligation DAG · Hard NML Walls · 20-Op S_b · LFL Dead Ends · Proof Ladder · 0.80 Publish Gate"]
        MCL["MCL-Lite Meta-Controller\nFail-Closed Guards · Policy Lattice (min_sample=8) · Failure Observations · Reflect & Steer"]
        PORT["Portals & Coherence Anchor\nPure-NumPy SVD · Anti-Echo n_ind · Incidence · Real Form<=Inf Parity · Compaction Floor"]
        VER["Claim-Truth AST & Deterministic Verifier\nFail-Closed Tri-State SignedVerdict"]
        MEM["2-Tier Scoped Memory & KG\nWorking Set MD · 4 Strict Scopes · 30d Forget/Restore · Bi-Temporal KG · Proposal-Only Dreaming"]
        BOSS["BOSS-Lite Controller\nDAG Order · TaskEnvelope · Cross-Family Critic · Local Repair · S-Head Crisis Veto"]
        VIZ["Observability & Visual Cockpit\n/health · /api/status · /api/events (SSE) · /tree · /api/mcl"]
    end

    subgraph Store["Local Persistence (~/.lattice-brain/)"]
        DB[("SQLite WAL (17 tables · 30 CHECK-guarded enums · FTS5 + NumPy Cosine · Append-Only run_events)")]
        WS["Markdown Working Set (DECISIONS.md · DEAD_ENDS.md · OPEN_LOOPS.md)"]
    end

    Agents <-->|"MCP stdio"| MCP
    CLI --> Braind
    MCP --> PLR & MCL & PORT & VER & MEM & VIZ
    BOSS --> PLR & MCL & VER
    PLR & MCL & PORT & MEM & VIZ --> DB
    MEM --> WS
```

---

## Core Capabilities

| Subsystem | What It Does |
|---|---|
| **PLR Obligation Engine** (`braind.plr.engine`) | Compiles typed obligation DAGs (rejecting empty graphs, cycles, and raw-code `eval` predicates), supports mid-flight sub-obligation refinement (`plr_obligation_refine`), enforces **Hard NML walls** pre-scoring, tracks **LFL dead ends**, enforces `0.50` single-sample cap & `0.80` Publish Gate, and supports deterministic override + obligation-local repair. |
| **MCL-Lite Meta-Controller** (`braind.plr.mcl`) | Captures bucketed `MetaControlState` signatures, enforces fail-closed `BossControlEnvelope` guards (never widens; falls back to `defer`), learns action utilities in SQLite (`mcl_telemetry`, `min_sample=8`), groups recurring failure signatures without leaking raw rejected text, and runs `reflect_and_steer` to pivot stagnant operators and update the next hypothesis generation. |
| **Coherence Anchor & Compaction** (`braind.plr.coherence_anchor`) | Boring Sentence Seed, real **Parity Gate** (`Form <= Inf`), 4 Frozen Coherence Tests, geodesic demotion to LFL, and `Form → Diag → Inv → Inf` context compaction protecting the indestructible goal + Hard NML floor. |
| **Portals Engine** (`braind.portals.engine`) | Pure-NumPy SVD fiber geometry ($\Delta, I_{RE}$), exact bipartite connected-component anti-echo-chamber support counting ($n_{\text{ind}}$), golden-ratio hardness $H(n)$, structural incidence checking, scoped claim transport (`candidate_evidence_only`), automatic revision-hash staleness, and contradiction demotion. |
| **Claim-Truth Verifier** (`braind.verifiers.claim_truth`) | AST linter detecting `VACUOUS_SUCCESS_ON_EXCEPTION` and `WRITE_CLAIM_WITHOUT_ROWCOUNT` + fail-closed tri-state deterministic command runner (`verified` / `falsified` / `unverifiable`). |
| **2-Tier Scoped Memory, KG & Dreaming** (`braind.memory.*`) | Plain Markdown Working Set + strict `global|user|project|thread` DB scopes (no silent downgrade), verbatim `MAXIMUM` bookmarks, hybrid FTS5 + cosine recall, 30-day forget/restore/purge tombstones + audit log, verbatim `sha256` span-grounded bi-temporal KG with contradiction flagging, and read-only proposal-only Idle Dreaming-Lite. |
| **BOSS-Lite Controller** (`braind.boss.*`) | In-process `WORKER → HARD NML → DETERMINISTIC VERIFIER → CROSS-FAMILY CRITIC` loop in topological DAG order, injecting active walls, LFL dead ends, and live MCL steering into every `TaskEnvelope`, with transport-blind OpenAI/Anthropic/Grok/Gemini/Ollama adapters and a clean `WorkerRunner` seam. |
| **Visual Reasoning Cockpit** (`braind.observability.*`) | Zero-dependency interactive HTML Reasoning Tree-Grid + Timeline Scrubber (`/tree`), live frontier HUD, memory snapshot, takeover ingestion card, and `/api/events?stream=1` SSE telemetry stream. |

---

## Quickstart

### 1. Install & Initialize

```bash
git clone https://github.com/textureai/LATTICE-BRAIN.git
cd LATTICE-BRAIN
pip install -e ".[dev]"

# Create ~/.lattice-brain/ (config.yaml, brain.db, working-set/)
braind init

# Install the zero-jargon `/lattice-brain` slash skill for T3 Code, Codex, Grok, Cursor, Antigravity & Claude
braind install-skills

# Verify SQLite WAL integrity, migrations, and all 30 CHECK-guarded enum columns
braind doctor
```

### 2. Connect to Your Agent Host (MCP Sidecar)

Point your MCP client at the installed `braind` binary (use the full path from `which braind` for GUI apps like T3 Code or Cursor):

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

Once `braind install-skills` is run, you never have to type MCP tool names or IDs—just use short plain-English subcommands in any chat thread:

| Command | What It Does |
|---|---|
| `/lattice-brain` or `/lattice-brain setup` | Asks 2–4 short plain-English questions (goal, hard no-gos, proof of done, design-first vs build-through) and compiles the brain state for you. |
| `/lattice-brain goal <description>` | Fast-path goal setup and execution. |
| `/lattice-brain handoff` | Logs dead ends, locks discovered constraints, writes handoff memory/checkpoint, and prints the 1-line resume command. |
| `/lattice-brain takeover` | Automatically loads the project's active/paused goal across threads (zero IDs needed) and drives straight through the remaining open obligations. |
| `/lattice-brain debug <symptom>` | Kill-test-first anti-loop debugging backed by LFL dead-end tracking and MCL steering. |
| `/lattice-brain research <problem>` | Multi-round ratcheting loop with hypothesis rationales, mid-flight obligation refinement, and honest checkpoints. |
| `/lattice-brain reflect` | Runs `mcl_reflect_and_steer` over the goal's trajectory to drop stagnant operators and steer the next hypothesis. |
| `/lattice-brain portal <A> -> <B>` | Stress-tests a cross-domain analogy for structural incidence, anti-echo support, and safe claim transport. |
| `/lattice-brain tree` / `tree current` / `memory` | Renders the interactive HTML Reasoning Tree scrubber, live frontier HUD, or memory snapshot. |
| `/lattice-brain verify` | Runs Claim-Truth AST checks + real tests + deterministic witness submission + `0.80` Publish Gate closure. |
| `/lattice-brain status` | Plain-English summary of active goals, obligations, walls, dead ends, portals, and recent memory. |

---

## CLI & Local HTTP Telemetry

```bash
# Live summary counts across all 17 SQLite tables
braind status

# Export an interactive HTML reasoning tree or cockpit snapshot
braind render-tree --view tree
braind render-tree --view current
braind render-tree --view memory

# Run proposal-only Idle Dreaming scan on a project
braind dream my-project

# Start local loopback HTTP + SSE telemetry & browser visualizer (default :7421)
braind serve-events --port 7421
# GET http://127.0.0.1:7421/health
# GET http://127.0.0.1:7421/api/status
# GET http://127.0.0.1:7421/api/events?stream=1
# GET http://127.0.0.1:7421/tree
# GET http://127.0.0.1:7421/api/mcl?goal_id=<goal_id>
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

All **51 unit, integration, MCP E2E, SQLite migration, visualizer, truthfulness, and adversarial stress tests** run locally in seconds with zero network access required. See `CAPABILITIES.json` for an honest, test-enforced inventory of implemented vs. future roadmap subsystems (Phase 2 OpenHarness ACP bridge and Phase 4 native T3 Electron Brain Rail remain explicitly marked `specified / 0%`).
