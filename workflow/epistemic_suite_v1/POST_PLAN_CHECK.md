# Post-Plan Check — `epistemic_suite_v1`

- **Status:** **PASS / READY FOR IMPLEMENTATION**
- **Date:** 2026-12-15

## Audit Findings & Guardrails
1. **Shared Working Tree Safety:** Sibling agent currently has uncommitted edits in `snapshot_viz.py`, `SKILL.md`, `cli.py`, `mcp_server/server.py`, `http_server.py`, and `test_tree_visualizer.py`. We will NOT touch `snapshot_viz.py` or `tree_viz.py` (our new panels live in `src/braind/observability/panel_viz.py` matching their CSS variables), and we will re-read `cli.py`, `mcp_server/server.py`, `http_server.py`, and `SKILL.md` immediately before each surgical additive edit.
2. **Unforgeability Contract (#1):** `plr_verify_command` MUST run commands with `shell=False` (argv list), fail closed (`unverifiable`) on missing binary/timeout, and stamp `"provenance": "server_executed"` inside the minted witness payload so audits can distinguish real server-executed evidence from self-reported agent claims.
3. **Staleness Safety (#2):** Staleness downgrades MUST only affect obligations whose *only* discharging witnesses became stale (if a fresher valid witness exists for the current file hashes, keep `discharged`!).
4. **Migration Safety (`1.2.0 -> 1.3.0`):** Preserve 100% of live `~/.lattice-brain/brain.db` rows and `seq` values; verify with an explicit upgrade test.
5. **No Silent Swallows:** Zero `except: pass` anywhere in new or modified code; optional `local_onnx`/`ollama` fallbacks MUST explicitly record `fallback_reason` in `Embedder.diagnostics()`.
