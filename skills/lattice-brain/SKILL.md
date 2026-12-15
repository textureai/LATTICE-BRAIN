---
name: lattice-brain
description: Interactive LATTICE-BRAIN workflow for T3 Code, Codex, Grok, Cursor, Antigravity, and Claude Code. Supports `/lattice-brain` (interactive setup Q&A), `goal`, `revise`, `todo`, `rules`, `rule`, `research`, `reflect`, `tree`, `tree current`, `memory`, `dream`, `check-diff`, `export`, `diagnostics`, `status`, `help`, `handoff`, `takeover`, `debug`, `portal`, and `verify` — zero MCP jargon required from the user.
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
     - Concrete `obligations` (include `rationale` on each step!) with `requires` edges (DAG order)
     - Any Hard NML walls (`nml_walls`)
   - Save key user decisions to `memory_remember(scope="project", project_id=<slug>, ...)` and `working_set_write`.
   - **Automatically render the Goal Kickoff & Plan Card** right after compiling so the user immediately sees you understood the goal, the ordered execution plan, minimal floor, cheapest kill-test, locked Hard NML guardrails, and any inherited project context:
     - Call `plr_render_tree(project_id=<slug>, goal_id=<goal_id>, view="kickoff", actor=<your actor name>)`.
     - If your host supports `html_preview` / `html_render` (e.g. T3 Code), preview `html_path` with `html_preview` and render it inline via `html_render` using the exact `contentHeight`. Otherwise link `html_path` with a short plain-English summary.
   - If the user picked **design first**: explore alternatives, log any rejected naive approach via `plr_branch_step` (refuted -> LFL dead end), summarize in plain English, and offer `/lattice-brain handoff`.
   - If the user picked **build straight through**: enter the **Autonomous Execution Loop** below immediately!

---

### 1b. `/lattice-brain revise <goal revision>` (Structurally Revise the Active Goal)
Structurally revise the active or paused goal mid-flight (changing scope, minimal floor, cheapest kill-test, adding/updating/superseding obligations, or adding/relaxing Hard NML walls) while preserving already-verified work.

1. Call `brain_context_pack(project_id=<slug>, thread_id="auto", query="active goal obligations walls")` and read `brain://goal/<active_goal_id>/state` to inspect exact existing `obligation_id`s and `wall_id`s.
2. Call `plr_goal_revise` with:
   - Only the goal fields that actually changed (`title`, `goal_text`, `minimal_floor`, `cheapest_kill_test`, `binding_constraint`, `publish_threshold`) — leave unchanged fields omitted so the diff accurately marks them `UNCHANGED`!
   - `reason`: concise plain-English summary of why the goal is being revised.
   - `add_obligations` (with `rationale`!), `update_obligations`, `supersede_obligation_ids`, `add_edges`, `add_nml_walls`, and/or `deactivate_wall_ids`. Preserve already-discharged obligations unless the revision explicitly invalidates them (`reset_if_discharged=True`).
3. **Automatically render the Goal Revision Diff Card** right after revising so the user sees the exact updated plan with `NEW`, `UPDATED`, `SUPERSEDED`, `RELAXED`, and `UNCHANGED` badges:
   - Call `plr_render_tree(project_id=<slug>, goal_id=<goal_id>, view="revise", actor=<your actor name>)`.
   - If running in T3 Code with `html_preview` / `html_render`, preview `html_path` with `html_preview` and render it inline via `html_render` using the exact `contentHeight`. Otherwise link `html_path` with a concise summary of what changed vs stayed the same.
4. Update `working_set_write` (`DECISIONS.md`) if the revision changes core architecture decisions, and continue execution or await user confirmation as appropriate.

---

### 1c. `/lattice-brain todo` & `/lattice-brain todo <item>` (Shared Project To-Do List)
Manage a persistent project-scoped To-Do backlog that **both the user and any agent/model** can add to, update, and complete across threads.

- **`/lattice-brain todo`** (no item): calls `project_todo(project_id=<slug>, action="list")` and displays the visual Project To-Do Board inline (`html_preview` + `html_render`).
- **`/lattice-brain todo <item>`**: calls `project_todo(project_id=<slug>, action="add", title=<item>, added_by="user")` (inferring `priority="high"`/`"urgent"` if the user specifies urgency, and linking the active `goal_id` if one exists) and renders the updated To-Do Board inline!
- **`/lattice-brain todo done <id or text>`** / **`start <id or text>`** / **`remove <id or text>`**: calls `project_todo(project_id=<slug>, action="done"|"start"|"delete", todo_id=<ref>)` and renders the updated To-Do Board inline.
- **Agent hygiene:** During complex multi-step work, proactively add discovered follow-up tasks via `project_todo(project_id=<slug>, action="add", title=..., added_by=<actor>)` and mark items `done` as you complete them.

---

### 1d. `/lattice-brain rules` & `/lattice-brain rule <new rule>` (Standing Master Agent Rules)
Standing directives automatically injected into the **indestructible Hard Floor** of `brain_context_pack` so every agent & model follows them on every goal.

- **`/lattice-brain rules`**: calls `master_rules(action="list", project_id=<slug>)` and displays the numbered Master Rules Card inline (`html_preview` + `html_render`).
- **`/lattice-brain rule <new rule>`**: calls `master_rules(action="add", statement=<new rule>, scope="global"` — or `scope="project"` if the user explicitly says "for this project" — `project_id=<slug>, enforcement="must"|"avoid"|"prefer")` and renders the updated Master Rules Card inline!
- **Interactive removal via chat:** Whenever the user asks in chat to remove, drop, or disable a rule (e.g., *"remove rule #2"*, *"drop the rule about mocks"*), call `master_rules(action="remove", rule_id=<#number, rule_id, or matching phrase>, project_id=<slug>)` and re-render the updated Master Rules Card inline.
- **Mandatory adherence:** On every goal, check `## MASTER RULES (FOLLOW FOR EVERY GOAL)` from `brain_context_pack` and follow every active rule without exception.

---

### 2. `/lattice-brain takeover` (Resume & Drive Toward the Active Goal)
Use when switching models/providers or opening a brand-new thread in T3 Code.

1. Derive `project_id` from cwd (or accept an explicit `<project_id>` argument if the user named one) and call `brain_context_pack(project_id=<slug>, thread_id="auto", query="active goal obligations walls dead ends decisions")`.
   - Because `brain_context_pack` falls back across threads automatically, you do NOT need the old `thread_id` or `goal_id`.
2. If an `active_goal_id` is returned, also read `brain://goal/<goal_id>/state` (or inspect obligations/edges in the context pack) to get the exact DAG order and every open obligation.
3. **Automatically render the Takeover Ingestion Card** right after ingesting context so the user gets immediate visual confirmation of everything inherited (goal progress, active Hard NML walls, LFL dead ends, Working Set/KG/memories, MCL steering, and next step):
   - Call `plr_render_tree(project_id=<slug>, view="takeover", actor=<your actor name>)`.
   - If your host supports `html_preview` / `html_render` (e.g. T3 Code), preview `html_path` with `html_preview` and render it inline via `html_render` using the exact `contentHeight`.
   - Otherwise, post a brief 3-line takeover confirmation (**Goal**, **Remaining work**, **Active guardrails**) with a clickable link to `html_path`.
4. **Immediately enter the Autonomous Execution Loop** (do NOT stop and wait for permission unless the goal is genuinely blocked on a missing user decision).

---

### 3. `/lattice-brain handoff` (Package State for Another Model or Later Session)
Use right before switching providers in T3 Code or pausing for the day.

1. Ensure every dead end / failed approach tried in this thread is recorded via `plr_branch_step` (refuted -> LFL).
2. Ensure every newly discovered hard constraint is recorded via `plr_nml_add(severity="hard", ...)`.
3. Persist agreed architecture decisions and open bottlenecks via `memory_remember(scope="project", project_id=<slug>, ...)` and `working_set_write` (`DECISIONS.md`, `DEAD_ENDS.md`, `OPEN_LOOPS.md`).
4. If the goal is still unfinished, call `plr_goal_close(..., next_intervention=<exact next experiment/lemma>, next_observable_result=<exact kill-test criterion>)` so the checkpoint surfaces directly in `brain_context_pack` on takeover.
5. Reply with:
   - What is verified & done
   - What obligations remain open (and the exact `next_intervention`)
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
1. Run `claim_truth_check(source_code, filename=<path>)` on every Python, TypeScript/JS, Go, or Rust file created or modified for the active goal. Fix any Claim-Truth findings and re-check.
2. Prefer **unforgeable server-executed witnesses**: call `plr_verify_command(goal_id, obligation_id, command=[...], cwd=<repo_root>, watch_paths=[...])` so `braind` itself executes the real test/build command, binds `git HEAD` + watched-file SHA-256 fingerprints, and mints a `server_executed` witness. (Never submit fake `single_sample` guesses — they cap at `0.50` and cannot pass the `0.80` Publish Gate.)
3. Run `plr_check_diff(project_id=<slug>, repo_path=<repo_root>)` to ensure zero Hard NML wall violations or Claim-Truth defects remain in the git diff; if `html_path` is returned and your host supports `html_preview` / `html_render`, render the **Diff Guard Panel** inline!
4. Call `plr_goal_close` (which automatically checks code staleness first and downgrades any obligation whose watched files drifted!) and report the exact closure outcome (`verified_conclusion`, `derived_contradiction`, `no_path`, or `honest_incomplete_checkpoint`) honestly.

---

### 7. `/lattice-brain research <problem>` (Iterative Ratchet Loop for Open / Hard Problems)
Use for unsolved, exploratory, or multi-round problems where one pass is not expected to reach universal closure.

1. Call `brain_context_pack(project_id=<slug>, thread_id="auto", query=<problem>)` to inherit existing goals, Hard NML walls, LFL dead ends, portals, and `next_intervention`.
2. If no active/paused goal exists, compile an initial DAG (`plr_goal_compile`) with known impossibility barriers as Hard NML walls and concrete computational/structural sub-obligations leading to the overarching target obligation.
3. **Ratchet Round Loop** (repeat while a concrete hypothesis/experiment remains within the turn or session budget):
   - Execute the next ready obligation with real deterministic compute / counterexample probes.
   - **Always record `rationale`** (why you chose that hypothesis/idea over alternatives, what wall or observation triggered it) on every `plr_branch_step`, `plr_goal_compile`, and `plr_obligation_refine` call so the reasoning tree explains every pivot clearly.
   - Immediately log every refuted hypothesis to LFL (`plr_branch_step(..., mark_dead_end=True, rationale=...)`) and every proven impossibility/counterexample boundary as a Hard NML wall (`plr_nml_add(severity="hard", ...)`).
   - Whenever a round isolates a sharper structural bottleneck on an open obligation, call **`plr_obligation_refine`** to decompose that obligation into concrete child sub-obligations (keep `supersede_parent=False` so the overarching proof/target gate stays intact unless genuinely replaced by mandatory children).
   - Ground cross-domain leaps with `portal_check` / `portal_transport`, re-anchor prose with `plr_coherence_reset`, and persist verified findings to `kg_manage` and Working Set files (`DECISIONS.md`, `DEAD_ENDS.md`, `OPEN_LOOPS.md`).
4. When pausing at a checkpoint (budget reached or switching models/threads), call `plr_goal_close` with a **specific** `next_intervention` and `next_observable_result` so `honest_incomplete_checkpoint` hands off exact direction — never bluff `verified_conclusion`. For unattended multi-round ratcheting in T3 Code, pair with `/goal` or a fresh cross-model `/lattice-brain takeover` thread.

---

### 8. `/lattice-brain tree`, `/lattice-brain tree current`, & `/lattice-brain memory` (Visual Feedback Cockpit)
Render interactive visuals live from SQLite, Working Set, and MCL-Lite:
- **`/lattice-brain tree [project_id]`** (`view="tree"`): Full 4-column Reasoning Tree-Grid + Timeline Scrubber showing every step and *why each hypothesis was chosen*.
- **`/lattice-brain tree current [project_id]`** (`view="current"`): Focused **Live Frontier HUD** (open obligations, live MCL steering + preferred/avoided operators, competing PML hypotheses with $S_b$ bars, guarding Hard NML walls, recent LFL dead ends, and a 1-click **Memory Snapshot** tab).
- **`/lattice-brain memory [project_id]`** (`view="memory"`): **Current Memory Snapshot** (Working Set files, Scoped Memories & Bookmarks, Bi-Temporal Knowledge Graph facts with verbatim spans, Pending Dream Proposals, and live scope/text filters).

1. Call `plr_render_tree(project_id=<slug>, view="tree"|"current"|"memory")` (or pass `goal_id` if specified).
2. If running in T3 Code with `html_preview` / `html_render`, preview `html_path` with `html_preview` and render it inline with `html_render` using the preview's exact `contentHeight`. Otherwise return the clickable link to `html_path`.

---

### 9. `/lattice-brain reflect` (MCL Meta-Control Reflection & Next-Hypothesis Steering)
Inspect the goal's full trajectory of reasoning steps, failure signatures, stagnant operators, and Policy Lattice telemetry, then explicitly steer the next hypothesis generation.

1. Call `mcl_reflect_and_steer(goal_id=<active_goal_id>)` (and `mcl_failure_observations` if deeper failure grouping is needed).
2. Summarize in plain English: what patterns failed, which operators to stop repeating, which orthogonal operators to try next, and the concrete next hypothesis.
3. After executing the steered step, call `mcl_record_decision` so the Policy Lattice learns whether the pivot improved completeness or reduced contradictions.

---

### 10. `/lattice-brain status [project_id]` (Live Status & State Update Card)
Show a crisp live snapshot of where the project stands and what changed recently (recent `run_events` feed, latest verified wins, open blocker, next planned intervention, MCL steering, and memory/KG/wall counts).

1. Call `plr_render_tree(project_id=<slug>, view="status")` (or pass `goal_id` if specified). Also emit this card at the end of a research round or checkpoint when summarizing progress.
2. If running in T3 Code with `html_preview` / `html_render`, preview `html_path` with `html_preview` and render it inline via `html_render` using the exact `contentHeight`.
3. On non-HTML hosts, call `brain_context_pack(project_id=<slug>, thread_id="auto", query="status")` and summarize in plain English with a link to `html_path`.

---

### 11. `/lattice-brain help` (Interactive Guide & Command Reference Box)
Show an interactive overview card explaining everything LATTICE-BRAIN does (Obligation DAG & PLR, Hard NML walls, MCL-Lite & Portals, Memory/KG/Dreaming) plus filterable command reference and live store counts.

1. Call `plr_render_tree(view="help")`.
2. If running in T3 Code with `html_preview` / `html_render`, preview `html_path` with `html_preview` and render it inline via `html_render` using the exact `contentHeight`. Otherwise return a plain-English summary with a clickable link to `html_path`.

---

### 12. `/lattice-brain dream [scan | approve <id> | reject <id>]` (Idle Dreaming Review Panel)
Scan completed goals, KG contradictions, and confirmed portals into proposal-only Idle Dreaming suggestions — and review/approve/reject them in a rich interactive panel without ever auto-mutating canonical memory.

1. Call `memory_dream_review(action="scan"|"list"|"approve"|"reject", project_id=<slug>, proposal_id=<id>)`.
2. **Always show the Dreaming Review Panel:** if running in T3 Code with `html_preview` / `html_render`, preview `html_path` with `html_preview` and render it inline via `html_render` using the exact `contentHeight`. Otherwise summarize pending proposals and include the clickable link to `html_path`.

---

### 13. `/lattice-brain check-diff [--staged]` (Hard NML + Multi-Language Claim-Truth Diff Guard Panel)
Scan the current repository's `git diff` against every active Hard NML exclusion wall and run multi-language Claim-Truth checks (Python, TypeScript/JS, Go, Rust) across modified files.

1. Call `plr_check_diff(project_id=<slug>, repo_path=<cwd>, staged=<bool>)`.
2. **Always show the Diff Guard Panel:** preview `html_path` via `html_preview` and render inline via `html_render` (or summarize violations + link `html_path`), and list any Hard NML or Claim-Truth defects to fix before committing.

---

### 14. `/lattice-brain export` or `/lattice-brain audit` (Epistemic PR Audit & Portable Bundle Panel)
Generate a GitHub PR-ready Markdown Epistemic Audit Summary (discharged obligations, unforgeable `server_executed` witnesses, Hard NML walls honored, LFL dead ends avoided) plus a shareable HTML Audit Panel and portable JSON bundle.

1. Call `brain_export(project_id=<slug>, fmt="markdown", export_panel=True)`.
2. Render `html_path` inline via `html_preview` + `html_render` (if supported) and provide the PR-ready Markdown summary.

---

### 15. `/lattice-brain diagnostics` (Host MCP Wiring & Semantic Embedding Panel)
Inspect MCP host wiring (Codex, Grok, Cursor, Antigravity, Gemini CLI, Claude), live stdio MCP probe, offline semantic embedding backend (`local_onnx` / `ollama` / `local_hash`), and SQLite WAL health.

1. Call `brain_diagnostics(run_mcp_probe=True, export_panel=True)`.
2. Render `html_path` inline via `html_preview` + `html_render` (or summarize with link to `html_path`).

---

## Autonomous Execution Loop (How You Drive a Goal Once Active / Taken Over)

While any mandatory obligation on the active goal is not `discharged`:
1. Pick the next ready open obligation respecting `requires` / `precedes` DAG order.
2. Before writing code, check your planned change against **every Hard NML wall** and **every LFL dead end** from `brain_context_pack`.
3. Implement the smallest clean change that satisfies the obligation.
4. If your approach hits a dead end or fails a test for structural reasons, record it with `plr_branch_step` (`mark_dead_end=True`, plus `rationale` explaining why you chose that hypothesis) so it enters LFL, then call **`mcl_reflect_and_steer`** to reflect on the failed trajectory and shift your next hypothesis to a different operator/strategy instead of repeating the same failure.
5. Run `claim_truth_check` on modified Python files and run real deterministic verification commands (e.g. `pytest`).
6. If verification fails, call `plr_repair_obligation` for that specific obligation and repair locally (do not wipe out already-discharged obligations).
7. When verification passes, call `plr_witness_submit` with `confidence_basis="deterministic_compute"` and concrete test output in `payload`, and record the outcome via `mcl_record_decision` so MCL learns what worked.
8. Once all mandatory obligations are discharged, call `plr_goal_close` and report the verified outcome + any follow-up memories saved.

## Memory Etiquette
Never say *"Based on your memories..."* or *"According to my memory..."* — just apply recalled context naturally.
