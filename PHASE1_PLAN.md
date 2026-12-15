# Phase 1 Implementation Plan — `braind` Sidecar & MCP Server

> **Goal:** Ship the standalone `braind` local Python sidecar + SQLite + Markdown Working Set + MCP server (`Mode A`) so Claude Code, OpenAI Codex, Grok Build, and unmodified stock T3 Code immediately gain PLR Obligations, PML/NML/LFL, Branching, Coherence Anchor, Claim-Truth linting, and Scoped Memory.

---

## 1. Clean Directory Layout (`LATTICE-BRAIN/`)

```text
LATTICE-BRAIN/
├── SPEC.md
├── PHASE1_PLAN.md
├── pyproject.toml
├── config.example.yaml
├── src/
│   └── braind/
│       ├── __init__.py
│       ├── cli.py                   # `braind mcp [--http]`, `braind init`, `braind status`, `braind doctor`
│       ├── config.py                # Pydantic config loader (~/.lattice-brain/config.yaml)
│       ├── constants.py             # SINGLE SOURCE OF TRUTH for all enums, weights, thresholds
│       ├── db/
│       │   ├── __init__.py
│       │   ├── schema.py            # Generates SQLite DDL + CHECK constraints directly from constants.py
│       │   ├── store.py             # SQLite WAL connection, migrations, append-only run_events helper
│       │   └── vectors.py           # FTS5 + sqlite-vec hybrid search (graceful FTS5 fallback if no embedder)
│       ├── plr/
│       │   ├── __init__.py
│       │   ├── models.py            # GoalSpec, Obligation, SatisfactionSpec (typed, zero eval), Branch, Witness
│       │   ├── engine.py            # Compile, hard-NML pre-filter, S_b scoring, dominance pruning, Proof Ladder
│       │   ├── closure.py           # Publish Gate (theta=0.80, 0.50 single-sample cap, 4 honest endings)
│       │   └── coherence_anchor.py  # Boring Sentence Seed, R_down/R_up Parity, 4 Coherence Tests, Geodesic Reset
│       ├── verifiers/
│       │   ├── __init__.py
│       │   └── claim_truth.py       # Pure-Python AST claim-truth linter (vacuous success / unchecked writes)
│       ├── memory/
│       │   ├── __init__.py
│       │   ├── working_set.py       # Markdown files (MEMORY/DECISIONS/DEAD_ENDS/OPEN_LOOPS) + §7 prompt rules
│       │   └── store.py             # Scoped CRUD, hybrid recall, bookmarks, 30-day forget/restore tombstones
│       └── mcp_server/
│           ├── __init__.py
│           ├── server.py            # Official Python `mcp` SDK server (stdio default + optional Streamable HTTP)
│           ├── tools.py             # 11 Phase-1 tools (plr_*, memory_*, working_set_*, brain_context_pack)
│           └── resources.py         # brain://context/active, brain://goal/{id}/state, brain://working-set/{scope}
└── tests/
    ├── test_vocabulary_sync.py      # Asserts every SQLite CHECK matches constants.py exactly
    ├── test_plr_obligations.py      # Positive + negative controls (empty graph, eval-string rejection, local repair)
    ├── test_nml_and_branching.py    # Hard NML wall beats max score; NO_PATH; dominance pruning; LFL retention
    ├── test_closure_and_truth.py    # 0.50 single-sample cap; vacuous check -> unverifiable; honest checkpoint; AST lint
    ├── test_coherence_anchor.py     # Boring seed rank order; 4 tests; ungrounded demotion to LFL
    ├── test_memory_scopes.py        # Scope strictness; hybrid search; 30-day tombstone forget/restore; §7 forbidden phrases
    └── test_mcp_e2e.py              # Full MCP client<->server round-trip + mid-thread provider-switch persistence
```

---

## 2. Minimal Dependencies (`pyproject.toml`)

Keep the dependency tree lean and pure-Python wherever possible (Python `>= 3.11`):
- `pydantic >= 2.7` — strict `extra="forbid"` schemas
- `mcp >= 1.6` — official Model Context Protocol server SDK (stdio + Streamable HTTP)
- `pyyaml >= 6.0` — `config.yaml`
- `typer >= 0.12` — clean CLI (`braind mcp`, `braind init`, `braind status`)
- `sqlite-vec >= 0.1.6` — single-file vector index inside SQLite (optional graceful degradation to FTS5 if unavailable)
- `httpx >= 0.27` — optional embedding API calls (Ollama / OpenAI-compatible)
- Dev: `pytest >= 8.0`, `pytest-asyncio`

---

## 3. Build Order (6 Tight Vertical Slices)

1. **Slice 1 — Foundations (`constants.py`, `db/schema.py`, `db/store.py`, `config.py`):**
   - Author single-source vocabularies and programmatic SQLite `CHECK` generator.
   - Bootstrap all 10 tables in `brain.db` (even Phase-3 Portal/KG/Dream tables exist cleanly from day 1 so migrations stay minimal).
   - Lock `test_vocabulary_sync.py`.
2. **Slice 2 — PLR Core (`plr/models.py`, `plr/engine.py`, `plr/closure.py`):**
   - Port & simplify Obligation Graph + typed `SatisfactionSpec` (no raw code strings).
   - Implement Hard NML pre-filter, $S_b$ scoring, dominance pruning, LFL dead-end retention, monotonic Proof Ladder, `0.50` single-sample cap, and `0.80` Publish Gate with 4 honest endings.
   - Lock `test_plr_obligations.py`, `test_nml_and_branching.py`, `test_closure_and_truth.py`.
3. **Slice 3 — Coherence Anchor & Claim-Truth Linter (`plr/coherence_anchor.py`, `verifiers/claim_truth.py`):**
   - Clean standalone port of Boring Sentence Seed, $R_\downarrow / R_\uparrow$ parity check, 4 Frozen Coherence Tests, geodesic demotion, and AST vacuous-success/unchecked-write checks.
   - Lock `test_coherence_anchor.py`.
4. **Slice 4 — 2-Tier Scoped Memory (`memory/working_set.py`, `memory/store.py`, `db/vectors.py`):**
   - Markdown Working Set reader/writer (`MEMORY.md`, `DECISIONS.md`, `DEAD_ENDS.md`, `OPEN_LOOPS.md`) + §7 natural-use application instruction.
   - SQLite `FTS5` + `sqlite-vec` hybrid union search, strict scope validation (`global | user | project | thread`), verbatim bookmarks, 30-day forget/restore tombstones + audit log.
   - Lock `test_memory_scopes.py`.
5. **Slice 5 — MCP Server & CLI (`mcp_server/*`, `cli.py`):**
   - Wire the 11 Phase-1 tools and 3 `brain://` resources over stdio (default) and Streamable HTTP (`--http 127.0.0.1:7420`).
   - Add `braind init` (creates `~/.lattice-brain/` + starter config + prints ready-to-paste MCP snippets for T3 Code, Claude Code, Codex, and Grok).
   - Lock `test_mcp_e2e.py` simulating two different agents sharing one `(project_id, thread_id)` handoff.
6. **Slice 6 — Live Smoke Test with Real Commercial Agent:**
   - Attach `braind mcp` to Claude Code / Codex / T3 Code on a real repo task.
   - Verify pre-turn context injection, obligation compilation, hard NML enforcement, LFL dead-end persistence across provider switch, and honest closure gating.

---

## 4. Target Client Wiring (Zero Fork Required in Phase 1)

Any MCP-capable client (T3 Code MCP bridge, Claude Code `.mcp.json`, Codex `config.toml`, OpenHarness `.oh/config.yaml`) plugs in with one entry:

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

And a thin 1-page agent instruction snippet (`braind init --emit-skill`) tells the commercial agent:
1. Call `brain_context_pack` at the start of any non-trivial task.
2. Call `plr_goal_compile` before editing or proposing solutions on multi-step problems.
3. Log dead ends via `plr_branch_step` and hard constraints via `plr_nml_add`.
4. Submit real evidence via `plr_witness_submit` and close via `plr_goal_close` — never claim solved without passing the Publish Gate.
