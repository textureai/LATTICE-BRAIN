---
name: lattice-brain
description: Interactive LATTICE-BRAIN workflow for T3 Code, Codex, Grok, Cursor, Antigravity, and Claude Code. Supports `/lattice-brain` (interactive setup Q&A), `goal`, `handoff`, `takeover`, `debug`, `portal`, `verify`, and `status` — zero MCP jargon required from the user.
---
# LATTICE-BRAIN Interactive Skill (`/lattice-brain`)

**Core UX Rule:** The user should NEVER have to type MCP tool names, JSON schemas, `project_id`, `thread_id`, or PLR/NML jargon. YOU handle all `lattice-brain` MCP calls silently under the hood, ask short plain-English questions only when genuinely needed, and drive work to verified completion.

## Automatic Identity Defaults (Never Ask the User for IDs)

- **`project_id`**: Always derive automatically from the current workspace/git repo root folder name, lowercased and slugified (e.g., `/Users/.../lease-bench` -> `lease-bench`).
- **`thread_id`**: Use the current thread/session identifier if known, or reuse the `thread_id` of the project's active goal returned by `brain_context_pack` (if starting fresh, use a clean slug like `main` or `<goal-slug>`).
- **`actor`**: Your current agent/provider name (e.g. `codex`, `grok`, `cursor`, `antigravity`, `claude`).

---

## Subcommands (Parse the User's Invocation)

### 1. `/lattice-brain` or `/lattice-brain setup` or `/lattice-brain goal <description>`
Start a new structured goal with minimal friction.

1. First call `brain_context_pack(project_id=<slug>, thread_id="auto", query=<user text or "active goal">)` to check if an active goal or project memory already exists.
2. **Ask 2–4 short plain-English questions ONLY for what's missing** (use structured multiple-choice questions if your host supports them, otherwise 3 concise numbered bullets — **never** expose terms like "NML", "LFL", "binding_constraint", or "satisfaction spec" in your questions):
   - *Goal:* (Skip if the user already stated it) "What are we building or fixing?"
   - *Hard no-gos:* "Any strict rules or things we must NOT break or do?" -> translate into Hard NML walls (`severity="hard"`).
   - *Proof of done:* "How should I prove it really works (e.g. unit/stress tests, live command, linter)?" -> translate into concrete obligations & `cheapest_kill_test`.
   - *Mode:* "Design & lock constraints first (so you can hand off to another model), or build and verify straight through?"
3. Once answered (or immediately if the user already gave enough detail):
   - Call `plr_goal_compile` with:
     - `binding_constraint`, `minimal_floor`, `cheapest_kill_test`
     - Concrete `obligations` with `requires` edges (DAG order)
     - Any Hard NML walls (`nml_walls`)
   - Save key user decisions to `memory_remember(scope="project", project_id=<slug>, ...)` and `working_set_write`.
   - If the user picked **design first**: explore alternatives, log any rejected naive approach via `plr_branch_step` (refuted -> LFL dead end), summarize in plain English, and offer `/lattice-brain handoff`.
   - If the user picked **build straight through**: enter the **Autonomous Execution Loop** below immediately!

---

### 2. `/lattice-brain takeover` (Resume & Drive Toward the Active Goal)
Use when switching models/providers or opening a brand-new thread in T3 Code.

1. Derive `project_id` from cwd and call `brain_context_pack(project_id=<slug>, thread_id="auto", query="active goal obligations walls dead ends decisions")`.
   - Because `brain_context_pack` falls back across threads automatically, you do NOT need the old `thread_id` or `goal_id`.
2. If an `active_goal_id` is returned, also read `brain://goal/<goal_id>/state` (or inspect obligations/edges in the context pack) to get the exact DAG order and every open obligation.
3. Post a **brief 3-line takeover confirmation** to the user (no walls of text):
   - **Goal:** `<title>`
   - **Remaining work:** `<list of open obligations in dependency order>`
   - **Active guardrails:** `<count of Hard NML walls + count of LFL dead ends I will avoid>`
4. **Immediately enter the Autonomous Execution Loop** (do NOT stop and wait for permission unless the goal is genuinely blocked on a missing user decision).

---

### 3. `/lattice-brain handoff` (Package State for Another Model or Later Session)
Use right before switching providers in T3 Code or pausing for the day.

1. Ensure every dead end / failed approach tried in this thread is recorded via `plr_branch_step` (refuted -> LFL).
2. Ensure every newly discovered hard constraint is recorded via `plr_nml_add(severity="hard", ...)`.
3. Persist agreed architecture decisions and current file status via `memory_remember(scope="project", project_id=<slug>, ...)` and `working_set_write(scope="project", scope_id=<slug>, filename="HANDOFF.md", ...)`.
4. Reply with:
   - What is verified & done
   - What obligations remain open
   - Exact copy-paste prompt for the next thread/model: **`/lattice-brain takeover`**

---

### 4. `/lattice-brain debug <symptom>` (Anti-Loop Debugging)
1. Call `brain_context_pack` to check for existing dead ends or walls.
2. Compile a debugging goal (`plr_goal_compile`) whose **first obligation is the cheapest deterministic reproduction / kill-test** (`o_repro`), followed by root-cause isolation (`o_root_cause`), fix (`o_fix`), and regression verification (`o_verify`).
3. Every time a hypothesis is falsified, **immediately log it via `plr_branch_step`** (so it enters LFL dead ends — never retry a refuted hypothesis!).
4. When a root-cause invariant is discovered, lock it in with `plr_nml_add`.
5. Only close via `plr_goal_close` once deterministic reproduction + fix tests pass.

---

### 5. `/lattice-brain portal <idea A> -> <idea B>` (Cross-Domain Analogy Check)
1. Extract explicit `endpoint_a` and `endpoint_b` (elements, relations, constraint tags, scope, incidence).
2. Call `portal_check` honestly — do NOT inflate independent supports (paraphrases of one source share the same `source_artifact_id`).
3. If the portal passes, call `portal_transport` for the target claim and clearly explain that transferred claims are `candidate_evidence_only` until verified in the target domain.
4. If the formalism outruns plain understanding, call `plr_coherence_reset` and re-ground from a boring plain-English sentence.

---

### 6. `/lattice-brain verify` (Audit & Honest Closure)
1. Run `claim_truth_check` on every Python file created or modified for the active goal. Fix any `VACUOUS_SUCCESS_ON_EXCEPTION` or `WRITE_CLAIM_WITHOUT_ROWCOUNT` findings and re-check.
2. Run the project's actual test/build/check commands in the terminal.
3. Submit real deterministic evidence via `plr_witness_submit(..., confidence_basis="deterministic_compute", ...)` for each verified obligation. Never submit fake `single_sample` guesses (they cap at `0.50` and cannot pass the `0.80` Publish Gate).
4. Call `plr_goal_close` and report the exact closure outcome (`verified_conclusion`, `partial_grounded`, `unverified`, or `no_path`) honestly.

---

### 7. `/lattice-brain status`
Call `brain_context_pack(project_id=<slug>, thread_id="auto", query="status")` and summarize in plain English: active goals, open vs discharged obligations, Hard NML walls, LFL dead ends, active portals, and recent project memories.

---

## Autonomous Execution Loop (How You Drive a Goal Once Active / Taken Over)

While any mandatory obligation on the active goal is not `discharged`:
1. Pick the next ready open obligation respecting `requires` / `precedes` DAG order.
2. Before writing code, check your planned change against **every Hard NML wall** and **every LFL dead end** from `brain_context_pack`.
3. Implement the smallest clean change that satisfies the obligation.
4. If your approach hits a dead end or fails a test for structural reasons, record it with `plr_branch_step` (refuted -> LFL) and pivot cleanly instead of repeating the same failure.
5. Run `claim_truth_check` on modified Python files and run real deterministic verification commands (e.g. `pytest`).
6. If verification fails, call `plr_repair_obligation` for that specific obligation and repair locally (do not wipe out already-discharged obligations).
7. When verification passes, call `plr_witness_submit` with `confidence_basis="deterministic_compute"` and concrete test output in `payload`.
8. Once all mandatory obligations are discharged, call `plr_goal_close` and report the verified outcome + any follow-up memories saved.

## Memory Etiquette
Never say *"Based on your memories..."* or *"According to my memory..."* — just apply recalled context naturally.
