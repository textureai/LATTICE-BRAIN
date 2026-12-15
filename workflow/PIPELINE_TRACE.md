# PIPELINE_TRACE — `lattice_brain_sidecar_v1`

## Flow A — Happy Path (MCP Mid-Thread Handoff: Claude Code → Codex)
1. **Agent A (`claude_code`) calls `plr_goal_compile`** (`mcp_server/server.py` → `PLREngine.compile_goal`):
   - Validates non-empty obligations, acyclic DAG, zero `eval` strings.
   - Writes `goals`, `obligations`, `nml_walls`, and `run_events(event_type='goal_compiled')` atomically inside `BrainStore.transaction()`.
2. **Agent A proposes violating branch via `plr_branch_step`** (`PLREngine.step_branch`):
   - `_wall_matches` fires **before** scoring → inserts into `branches(manifold='lfl', proof_status='contradicted')`, logs `branch_rejected_nml`, returns `{"accepted": False, "code": "HARD_NML_VIOLATED", "no_path": True}`.
3. **Agent A writes decision via `working_set_write`** (`WorkingSetManager.write_entry`):
   - Appends timestamped line to `<ws>/projects/repo_x/DECISIONS.md`, logs `working_set_updated`.
4. **Mid-thread provider switch → Agent B (`codex`) calls `brain_context_pack`** (`BrainRuntime.build_context_pack`):
   - Reads active goals, hard NML walls, open obligations, LFL dead ends, Working Set Markdown, hybrid FTS5+cosine memories, and active Portals.
   - Runs `compact_context_layers` (`Form→Diag→Inv→Inf`) with indestructible floor.
   - Returns exact inherited state to Agent B.
5. **Agent B verifies via `plr_witness_submit` & closes via `plr_goal_close`**:
   - Inserts `witnesses(verdict='verified', confidence=1.0, confidence_basis='deterministic_compute')`.
   - Advances `obligations.status='discharged'`, `proof_status='replay_verified'`.
   - `evaluate_publish_gate` returns `{"outcome": "verified_conclusion", "publishable": True}`.
- **Status:** **WORKING** (proven in `tests/test_mcp_e2e.py::test_mcp_full_lifecycle_and_mid_thread_provider_switch`).

---

## Flow B — Edge / Failure & Recovery Path (BOSS-Lite Claim-Truth Defect → Local Repair → Cross-Family Critic)
1. **`BossController.run_goal(gid)`** → `execute_obligation(gid, oid)` Attempt 1:
   - Dispatches `FakeWorker("anthropic")` with `TaskEnvelope` containing hard NML walls & empty LFL.
   - Worker returns Python code containing an unchecked guarded SQL `UPDATE` returning `{"ok": True}`.
2. **`PLREngine.step_branch`** admits candidate branch to `pml` (no NML violation).
3. **Deterministic Verifier (`verify_python_code`)** inspects AST → catches `WRITE_CLAIM_WITHOUT_ROWCOUNT` → returns `SignedVerdict(verdict='falsified', confidence=1.0)`.
4. **`PLREngine.submit_witness`** records falsified `deterministic_test` witness, marks obligation `contradicted`, demotes branch to `lfl` with `deterministic_override`.
5. **`PLREngine.repair_obligation`** resets ONLY the failed obligation to `eligible`, keeps failed attempt in `lfl`, logs `obligation_repaired`.
6. **Attempt 2:** `build_task_envelope` injects Attempt 1's LFL dead end → Worker emits rowcount-checked code → `verify_python_code` returns `verified` → Cross-family `FakeCritic("openai")` returns `{"verdict": "verified", "confidence": 0.92}` → Obligation advances to `discharged` → `close_goal` returns `verified_conclusion`.
- **Status:** **WORKING** (proven in `tests/test_boss_controller.py::test_boss_pipeline_catches_claim_truth_defect_repairs_and_passes_cross_critic`).
