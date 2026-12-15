# Failure Cases Observed in Pass 2 (Raw Evidence)

## Failure Case 1 — `GAP-A` (`WITNESS_STALENESS_LEAK`)
- **Test:** `tests/test_adversarial_stress.py::test_stress_witness_independence_group_and_freshness`
- **Observed Error (before Pass-3 repair):**
  ```
  AssertionError: GAP-A: stale witness was counted as current!
  assert 'discharged' != 'discharged'
  ```
- **Root Cause:** `PLREngine.submit_witness` queried `witnesses` without selecting `created_at` or filtering against `EvidenceRequirement.freshness_max_age_seconds`.
- **Disposition:** Fixed in Pass 3 (`src/braind/plr/engine.py`); re-verified PASS.

## Failure Case 2 — `GAP-B` (`BOSS_DAG_ORDER_VIOLATION`)
- **Test:** `tests/test_adversarial_stress.py::test_stress_boss_dag_topological_execution_order`
- **Observed Error (before Pass-3 repair):**
  ```
  AssertionError: GAP-B: ran out of DAG order: ['Deploy binary', 'Build binary']
  ```
- **Root Cause:** `BossController.run_goal` looped over `state["obligations"]` in DB insertion order (`created_at ASC`), ignoring `obligation_edges` (`requires` / `precedes`).
- **Disposition:** Fixed in Pass 3 (`src/braind/boss/controller.py::_topological_obligation_order`); re-verified PASS (`['Build binary', 'Deploy binary']`).
