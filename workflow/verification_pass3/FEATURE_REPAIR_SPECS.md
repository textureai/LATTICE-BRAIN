# Feature Repair Specs (Pass 3 — Executed & Closed)

## Repair 1: `GAP-A` — Freshness Cutoff in `PLREngine.submit_witness`
- **File:** `src/braind/plr/engine.py`
- **Change:** Include `created_at` in the `SELECT ... FROM witnesses WHERE obligation_id = ? AND verdict = 'verified'` query; when `req.freshness_max_age_seconds is not None`, compute `cutoff_dt = datetime.now(timezone.utc) - timedelta(seconds=req.freshness_max_age_seconds)` and exclude any row with `datetime.fromisoformat(r["created_at"]) < cutoff_dt`.
- **Verification:** `test_stress_witness_independence_group_and_freshness` PASS.

## Repair 2: `GAP-B` — Topological DAG Execution in `BossController.run_goal`
- **File:** `src/braind/boss/controller.py`
- **Change:** Added `_topological_obligation_order(obligations, edges)` implementing Kahn's algorithm with `requires` (`to_id` before `from_id`) and `precedes` (`from_id` before `to_id`), deterministic insertion-order tie-breaking, and wired `run_goal` through it.
- **Verification:** `test_stress_boss_dag_topological_execution_order` PASS.

## Repair 3: `GAP-C` — Provider Adapter Mock-HTTP Coverage
- **Files:** `src/braind/boss/providers.py`, `tests/test_boss_controller.py`
- **Change:** Added optional `transport: httpx.BaseTransport | None = None` using `httpx.Client(transport=self._transport, timeout=...)` to both `OpenAICompatProvider` and `AnthropicCompatProvider`, plus `test_openai_and_anthropic_provider_adapters_mock_http`.
- **Verification:** `test_openai_and_anthropic_provider_adapters_mock_http` PASS.

## Repair 4: `GAP-D` — Read Surfaces for Audit & Support Tables
- **Files:** `src/braind/cli.py`, `src/braind/portals/engine.py`, `src/braind/memory/store.py`, `tests/test_portals.py`, `tests/test_memory_scopes.py`
- **Change:** Queried `schema_migrations` in `doctor`, added `PortalEngine.get_portal(portal_id)` returning persisted `portal_supports`, and added `MemoryStore.list_deletion_audit(memory_id=None, limit=50)` returning `memory_deletions`.
- **Verification:** Mechanical table audit reports `TABLES_TOTAL: 16`, `TABLES_NOT_READ_AND_WRITTEN: []`; CLI `doctor` reports `applied_migrations: ['1.0.0']`, `ok: True`.
