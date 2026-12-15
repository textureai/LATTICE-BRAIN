# Underspecified Items & Conscious Phase Deferrals

All Phase-1 (`braind` standalone desktop sidecar + BOSS-Lite) contracts were fully specified in `SPEC.md` and `workflow/PLAN.md` (with 5 spec details hardened during `POST_PLAN_CHECK` in `PLAN.md` §6.3.1).

The following items are **explicitly out-of-scope for Phase 1** and tracked honestly as `status: "specified"`, `completion_pct: 0` in `CAPABILITIES.json` (enforced by `tests/test_capabilities_truthfulness.py`):

1. **Phase 2 — OpenHarness ACP Worker Integration (`openharness_acp_worker`):**
   - `WorkerRunner` Protocol seam is implemented and tested in `src/braind/boss/controller.py`; live OpenHarness ACP process spawning awaits Phase-2 campaign.
2. **Phase 3 — Idle Dreaming Background Daemon Scheduler:**
   - Synchronous `IdleDreamer.run_cycle()` and `braind dream` CLI are implemented and verified; an OS-level idle timer (`launchd`/background loop) is deferred to Phase 3.
3. **Phase 4 — T3 Code Electron Native Brain Rail (`t3code_native_brain_rail`):**
   - Local `/api/status` and `/api/events?stream=1` SSE feeds are live and tested for T3 Code consumption; the TypeScript/React sidebar panel inside `pingdotgg/t3code` is deferred to Phase 4.
4. **Remote AI-LAB Cluster Deployment:**
   - Explicitly **waived by architecture** (`LATTICE-BRAIN` is 100% standalone desktop-only and MUST NOT couple to `AI-LAB` services, `ctrl-lead`, or lab DBs).
