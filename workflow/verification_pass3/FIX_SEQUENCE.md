# Pass 3 Repair Execution Sequence

All 4 prioritized Pass-2 fixes were executed atomically and verified green on the full suite:

1. **Step 1 (`GAP-A`):** Updated `src/braind/plr/engine.py::submit_witness` to fetch `created_at` and reject verified witnesses older than `EvidenceRequirement.freshness_max_age_seconds`.
2. **Step 2 (`GAP-B`):** Added `BossController._topological_obligation_order` in `src/braind/boss/controller.py` and wired `run_goal` to execute obligations in strict topological DAG order over `requires`/`precedes`.
3. **Step 3 (`GAP-D`):** Added production read paths for all 3 previously write-only tables:
   - `schema_migrations` in `src/braind/cli.py::doctor`
   - `portal_supports` in `src/braind/portals/engine.py::get_portal`
   - `memory_deletions` in `src/braind/memory/store.py::list_deletion_audit`
4. **Step 4 (`GAP-C` + Test Expansion):** Added `transport: httpx.BaseTransport | None = None` to `OpenAICompatProvider` and `AnthropicCompatProvider` in `src/braind/boss/providers.py`, added `test_openai_and_anthropic_provider_adapters_mock_http`, and updated `test_portals.py` and `test_memory_scopes.py` to exercise the new read APIs.
5. **Step 5 (Full Re-Verification):** Re-ran `pytest -v` (`38 passed in 2.33s`), mechanical table audit (`16/16` read & written), silent-except check (`0`), Claim-Truth AST dogfooding (`0`), and CLI `init`/`doctor`/`status` smoke verification (`exit 0`).
