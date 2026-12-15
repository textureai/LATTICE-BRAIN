# Prioritized Fixes (Pass 2 → Pass 3)

1. **P0 (`GAP-A` — Major):** Enforce `EvidenceRequirement.freshness_max_age_seconds` in `src/braind/plr/engine.py::submit_witness`. -> **COMPLETED**
2. **P0 (`GAP-B` — Major):** Enforce topological DAG order over `obligation_edges` (`requires`, `precedes`) in `src/braind/boss/controller.py::run_goal`. -> **COMPLETED**
3. **P1 (`GAP-C` — Minor):** Add injectable `httpx.BaseTransport` and mock-HTTP provider tests for `OpenAICompatProvider` and `AnthropicCompatProvider`. -> **COMPLETED**
4. **P1 (`GAP-D` — Minor):** Wire production read paths for `schema_migrations` (`cli.py::doctor`), `portal_supports` (`PortalEngine.get_portal`), and `memory_deletions` (`MemoryStore.list_deletion_audit`). -> **COMPLETED**
