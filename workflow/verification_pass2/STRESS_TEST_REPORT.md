# Stress Test Report — Pass 2 (`tests/test_adversarial_stress.py`)

- **Date:** 2026-12-15
- **Initial Pass-2 Run (before Pass-3 fixes):** `5 PASSED, 2 FAILED` (`1.07s`) — successfully exposed both Major defects (`GAP-A` and `GAP-B`) with exact reproducible assertions.
- **Post-Pass-3 Verification Run:** `7 PASSED, 0 FAILED` (part of `38 passed in 2.33s`).

## Adversarial Categories Tested

| # | Category | Test Case | Initial Pass-2 | Post-Pass-3 |
|---|---|---|---|---|
| 1 | Branch Explosion & `bounded_strict` Caps | `test_stress_branch_explosion_and_depth_cap` (3rd child fork rejected, depth > 6 rejected) | PASS | PASS |
| 2 | Replay Determinism (100% reproducible outcomes) | `test_stress_replay_determinism_100pct` (identical branch/closure/portal outcomes across independent SQLite DBs) | PASS | PASS |
| 3 | Witness Anti-Echo-Chamber & Staleness (`GAP-A`) | `test_stress_witness_independence_group_and_freshness` (3 witnesses in 1 group blocked; 2-hour stale witness rejected vs `max_age=60s`) | **FAILED (`GAP-A`)** | **PASS** |
| 4 | Memory Scope Isolation & Expired 30d Restore | `test_stress_memory_scope_isolation_and_expired_restore` (cross-project leakage blocked; day-35 restore rejected) | PASS | PASS |
| 5 | BOSS-Lite DAG Topological Order (`GAP-B`) | `test_stress_boss_dag_topological_execution_order` (`deploy requires build` declared out-of-order) | **FAILED (`GAP-B`)** | **PASS** |
| 6 | Multi-Thread Concurrent SQLite WAL Writes | `test_stress_concurrent_sqlite_wal_writes` (8 parallel threads × memory + event writes, zero lock errors) | PASS | PASS |
| 7 | Adversarial Inputs (NaN SVD, SQLi, Path Traversal) | `test_stress_adversarial_inputs_nan_injection_and_path_traversal` (`NaN`/`Inf` fiber rejected; SQL injection string stored safely as text; `../../etc/passwd` blocked) | PASS | PASS |
