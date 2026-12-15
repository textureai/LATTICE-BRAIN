# Deployment & Full Testing Verification Report — `epistemic_suite_v1`

- **Date:** 2026-12-15
- **Schema Version:** `1.3.0` (`1.0.0 -> 1.1.0 -> 1.2.0 -> 1.3.0` verified live on `~/.lattice-brain/brain.db`)
- **Result:** **PASS (62/62 tests green; live DB & skills verified)**

## Pass 1 -> Pass 2 -> Pass 3 Repair Summary
1. **Pass 1 caught `memory_vectors` vs `memory_embeddings` table name** in `MemoryStore.reindex_embeddings` -> fixed to `memory_embeddings` and verified by `test_offline_embeddings_auto_fallback_ollama_and_reindex`.
2. **Pass 1 caught `kg_edges` schema column mismatch** (`recorded_at` / `valid_time_start` / `source_text_hash`) in `portability.py` -> fixed to match exact `db/schema.py` columns and verified both by unit round-trip test and live export of `frankl-union-closed` (6 KG entities, 3 KG edges).
3. **Pass 2 live `braind doctor` caught `hosts_wired: 0` bug** because live host configs use hyphenated `"lattice-brain"` while `host_setup.py` checked only `"lattice_brain"` -> upgraded `host_setup.py` to default to `"lattice-brain"` and recognize both keys without creating duplicates -> live `braind doctor --panel` confirmed `"hosts_wired": 5` out of `6`.

## Authoritative Verification Evidence
- **Unit, Integration & Adversarial Pytest Suite:**
  - `PYTHONPATH=src python3 -m pytest -v` -> **`62 passed in 12.06s`** (including `test_epistemic_guards.py`, `test_dream_and_portability.py`, `test_hosts_and_embeddings.py`, `test_vocabulary_sync.py`, `test_capabilities_truthfulness.py`, and all 51 pre-existing tests).
- **Mechanical Conformance Sweep:**
  - `tables=18 dead_tables=[] claim_truth_findings=0 silent_excepts=0`
  - `canonical_enum_columns_guarded=30`
- **Live MCP Stdio Handshake Probe:**
  - `probe_mcp_stdio(resolve_braind_binary())` -> `ok=True`, `server_name="lattice-brain"`, `tool_count=29`.
- **Live Skills Deployment (`braind install-skills`):**
  - Synced to `~/.agents/skills/lattice-brain/SKILL.md`, `~/.gemini/config/skills/lattice-brain/SKILL.md`, `~/.claude/skills/lattice-brain/SKILL.md`.
- **Live DB & Interactive HTML Panels Generated:**
  - `braind doctor --panel` -> `ok: true`, `integrity_check: ok`, `journal_mode: wal`, `hosts_wired: 5/6`, panel: `~/.lattice-brain/visuals/diagnostics.html`.
  - `braind dream --review --panel` -> `1` pending proposal (`drm_66c3ee427ada`), panel: `~/.lattice-brain/visuals/all_dream_review.html`.
  - `braind export --project frankl-union-closed --format html` -> `bundle_sha256: 6e1807406422...`, panel: `~/.lattice-brain/visuals/frankl-union-closed_pr_audit.html`.
  - `braind status` -> live user data 100% preserved (`2,114` active memories, `2,284` run_events, `6` goals, `34` hard NML walls).
