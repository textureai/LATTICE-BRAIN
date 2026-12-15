# BOSS_INTEGRATION_REPORT — `lattice_brain_sidecar_v1`

- **Verdict:** **BOSS_INTEGRATED** (with 2 targeted hardening items logged in `GAPS_AND_FIX_PLAN.md`)

## 1. How Features Connect to BOSS-Lite
- `src/braind/boss/controller.py` (`BossController`) sits directly on top of `BrainRuntime` (`src/braind/runtime.py`), sharing the exact same `PLREngine`, `MemoryStore`, `WorkingSetManager`, `PortalEngine`, and `BrainStore` used by Mode-A MCP agents.
- **No worker self-certification:** `WorkerRunner.execute(envelope)` returns a candidate `BossRoleResult`. `BossController.execute_obligation` passes that candidate through:
  1. `PLREngine.step_branch` (**Hard NML pre-filter**, LFL retention, dedup)
  2. `verify_python_code` (AST Claim-Truth linter) + optional `deterministic_verifier` (`SignedVerdict` → `PLREngine.submit_witness`)
  3. Cross-family `critic.complete(...)` (`worker.family != critic.family` enforced in `__init__` when `require_cross_family_critic=True`) → fail-closed `_parse_critic_json` → `PLREngine.submit_witness`
  4. `PLREngine.repair_obligation` on failure (bounded by `max_repairs_per_obligation`)
  5. `S-Head` crisis check (`rejections / attempt > 0.50`) → `run_coherence_anchor` + `boss_crisis_veto` event
  6. `PLREngine.close_goal` (Publish Gate)

## 2. Task Envelope Integrity
- `BossController.build_task_envelope` constructs a bounded `TaskEnvelope` containing:
  - Target `obligation_title` & `falsification_condition`
  - All active **Hard NML Walls**
  - All prior **LFL Dead Ends** for the goal/obligation (structurally preventing AI-LAB's `FINDING_GOAL_DIRECTIVE_NOT_READ` dead-end blindness)
  - Bounded `BrainRuntime.build_context_pack` (Working Set + Scoped Memory + §7 rules + Active Portals)

## 3. Identified BOSS Hardening Gaps (Scheduled for Fix in Pass 3)
1. **GAP-B (DAG Order):** `BossController.run_goal` currently iterates `state["obligations"]` in `created_at ASC` order instead of topological sort over `obligation_edges` (`requires`/`precedes`).
2. **GAP-C (HTTP Provider Adapter Tests):** `OpenAICompatProvider` and `AnthropicCompatProvider` need unit tests using `httpx.MockTransport` verifying auth headers, Anthropic system-prompt extraction, and error propagation.
