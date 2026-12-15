# API Verification Matrix — MCP Tools, Resources, HTTP/SSE & CLI

## 1. MCP Tools (`src/braind/mcp_server/server.py`) — 17 / 17 Verified

| Tool Name | Underlying Engine Method | Tested In | Status |
|---|---|---|---|
| `brain_context_pack` | `BrainRuntime.context_pack` | `test_mcp_e2e.py` | PASS |
| `plr_goal_compile` | `PLREngine.compile_goal` | `test_mcp_e2e.py`, `test_plr_obligations.py` | PASS |
| `plr_nml_add` | `PLREngine.add_nml_wall` | `test_nml_and_branching.py` | PASS |
| `plr_branch_step` | `PLREngine.branch_step` | `test_mcp_e2e.py`, `test_nml_and_branching.py` | PASS |
| `plr_witness_submit` | `PLREngine.submit_witness` | `test_mcp_e2e.py`, `test_closure_and_truth.py`, `test_adversarial_stress.py` | PASS |
| `plr_repair_obligation` | `PLREngine.repair_obligation` | `test_plr_obligations.py` | PASS |
| `plr_goal_close` | `PLREngine.close_goal` | `test_mcp_e2e.py`, `test_closure_and_truth.py` | PASS |
| `coherence_anchor_check` | `run_coherence_anchor` | `test_coherence_anchor.py` | PASS |
| `portal_check` | `PortalEngine.check_and_record` | `test_mcp_e2e.py`, `test_portals.py` | PASS |
| `portal_transport` | `PortalEngine.transport_claim` | `test_mcp_e2e.py`, `test_portals.py` | PASS |
| `portal_demote` | `PortalEngine.demote_contradicted` | `test_portals.py` | PASS |
| `memory_remember` | `MemoryStore.remember` | `test_mcp_e2e.py`, `test_memory_scopes.py` | PASS |
| `memory_recall` | `MemoryStore.recall` | `test_mcp_e2e.py`, `test_memory_scopes.py` | PASS |
| `memory_forget` | `MemoryStore.forget` | `test_memory_scopes.py` | PASS |
| `memory_restore` | `MemoryStore.restore` | `test_memory_scopes.py`, `test_adversarial_stress.py` | PASS |
| `kg_assert_fact` | `BiTemporalKG.assert_fact` | `test_kg_and_dreaming.py` | PASS |
| `kg_query` | `BiTemporalKG.query` | `test_kg_and_dreaming.py` | PASS |

## 2. MCP Resources — 3 / 3 Verified

| Resource URI | Backing State | Status |
|---|---|---|
| `brain://status` | `BrainRuntime.status_snapshot()` | PASS |
| `brain://working-set/{project_id}` | `WorkingSetStore.read_pack(project_id=...)` | PASS |
| `brain://goals/{goal_id}` | `PLREngine.get_goal_state(goal_id)` | PASS |

## 3. Local Observability HTTP / SSE (`src/braind/observability/http_server.py`)

| Endpoint | Behavior | Tested In | Status |
|---|---|---|---|
| `GET /health` | `200 {"ok": true, "version": "1.0.0"}` | `test_mcp_e2e.py` | PASS |
| `GET /api/status` | Live table counts + DB/working-set metadata | `test_mcp_e2e.py` | PASS |
| `GET /api/events` | JSON event list (`since_seq`, `goal_id`, `limit`) | `test_mcp_e2e.py` | PASS |
| `GET /api/events?stream=1` | `text/event-stream` SSE (`id:`, `event:`, `data:`) | `test_mcp_e2e.py` | PASS |

## 4. CLI (`src/braind/cli.py`)

| Command | Verification | Status |
|---|---|---|
| `braind init --home <dir>` | Creates config, initializes SQLite DB & working-set, prints MCP wiring snippet (exit 0) | PASS |
| `braind doctor --config <cfg>` | Verifies `integrity_check == ok`, `journal_mode == wal`, `foreign_keys == True`, reads `schema_migrations` (`['1.0.0']`), reports `28` enum guards (exit 0) | PASS |
| `braind status --config <cfg>` | Prints live counts across goals/obligations/branches/NML/portals/memory/KG/dreams/events (exit 0) | PASS |
| `braind mcp` / `braind dream` / `braind serve-events` | Wired to `create_mcp_server`, `IdleDreamer.run_cycle`, `create_telemetry_server` | PASS |
