# GAPS_AND_FIX_PLAN — `lattice_brain_sidecar_v1`

## Identified Gaps (Post-Implementation Audit)

| Gap ID | Severity | Area | Description | Affected File(s) |
|---|---|---|---|---|
| `GAP-A` | Major | `PLREngine.submit_witness` | `EvidenceRequirement.freshness_max_age_seconds` is accepted in `SatisfactionSpec` but stale witnesses older than `max_age_seconds` are not filtered out before counting verified witnesses. | `src/braind/plr/engine.py` |
| `GAP-B` | Major | `BossController.run_goal` | Obligations execute in `created_at ASC` order instead of topological DAG order over `obligation_edges` (`requires` / `precedes`), which can run dependents before prerequisites. | `src/braind/boss/controller.py` |
| `GAP-C` | Minor | `boss/providers.py` | `OpenAICompatProvider` and `AnthropicCompatProvider` HTTP request/response serialization & error handling lack automated `httpx.MockTransport` unit tests. | `tests/test_boss_controller.py` |

## Ordered Fix Plan

### Phase 1 — Critical Correctness (`GAP-A` & `GAP-B`)
1. Enforce `freshness_max_age_seconds` in `PLREngine.submit_witness` by comparing `witness.created_at` against `now - timedelta(seconds=req.freshness_max_age_seconds)` when computing matching verified witnesses.
2. Add topological sorting (`_topological_obligation_order`) in `BossController.run_goal` honoring `requires` (prerequisite `to_id` before dependent `from_id`) and `precedes` (`from_id` before `to_id`).

### Phase 2 — Test Hardening (`GAP-C` + Pass-2 Adversarial Stress Suite)
3. Add `httpx.MockTransport` tests for `OpenAICompatProvider` and `AnthropicCompatProvider`.
4. Execute Pass-2 Adversarial Stress Suite (`tests/test_adversarial_stress.py`) and fold any newly discovered weaknesses into the Pass-3 repair pass before final closure.
