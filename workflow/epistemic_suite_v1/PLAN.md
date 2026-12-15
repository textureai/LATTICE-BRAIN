# Implementation Plan — Epistemic Loop & Cockpit Suite (`epistemic_suite_v1`)

## 1. Objective
Implement all 7 high-leverage `LATTICE-BRAIN` upgrades + matching zero-dependency interactive HTML UX panels (consistent with `snapshot_viz.py` / `tree_viz.py`), preserving 100% of existing and sibling-agent work:

1. **Unforgeable Deterministic Witnesses + Multi-Language Claim-Truth** (`plr_verify_command` MCP + `braind verify-cmd` + Python/TS/JS/Go/Rust checks)
2. **Code-Change Staleness Tracking** (bind witnesses to `git HEAD` + watched file `sha256`s; auto-downgrade stale obligations on `brain_context_pack` and `plr_goal_close`)
3. **Hard NML + Claim-Truth Diff Enforcement** (`braind check-diff`, `plr_check_diff` MCP, `braind install-hook` git pre-commit helper)
4. **Idle Dreaming Review Surface** (`memory_dream_review` MCP, `braind dream` review/approve/reject CLI, Dreaming Review HTML panel)
5. **One-Command Host Onboarding** (`braind setup-hosts` with backups, absolute `braind` path, live stdio MCP handshake probe, multi-host skill install)
6. **Real Offline Semantic Embeddings** (`local_onnx` / `ollama` / `auto` fallback + `MemoryStore.reindex_embeddings` + `braind reindex-embeddings`)
7. **Portable PR Audit Summary & JSON Bundle** (`braind export` / `braind import`, `brain_export` MCP, PR Markdown + portable JSON bundle)
8. **Interactive Cockpit HTML Panels** (`src/braind/observability/panel_viz.py`: Dreaming Review, Diff Guard, PR Audit Export, Host & Embedding Diagnostics; exposed via CLI, MCP, HTTP `/panel/*`, and `/lattice-brain` SKILL.md)

## 2. System Architecture Diagram

```mermaid
flowchart TB
    subgraph Triggers["CLI · MCP (28 tools) · HTTP /panel/* · Git Hook"]
        CLI["braind verify-cmd | check-diff | install-hook | dream | setup-hosts | reindex-embeddings | export | import"]
        MCP["FastMCP: plr_verify_command, plr_check_diff, memory_dream_review, brain_export, brain_diagnostics"]
        HTTP["HTTP: /panel/dream, /panel/diff, /panel/audit, /panel/diagnostics"]
    end

    subgraph Core["New & Upgraded Engines (Zero AI-LAB Coupling)"]
        CT["verifiers/claim_truth.py\nPython AST + TS/JS + Go + Rust"]
        STALE["verifiers/staleness.py\ngit HEAD + watched file sha256"]
        DIFF["verifiers/diff_guard.py\ngit diff vs Hard NML + Claim-Truth"]
        DRM["memory/dreaming.py\nlist_proposals + review_proposal + board"]
        HOST["host_setup.py\nAuto-detect, backup, wire, live MCP probe"]
        VEC["db/vectors.py\nlocal_onnx -> ollama -> local_hash"]
        PORT["portability.py\nExport JSON + PR Audit MD + Import"]
        PANELS["observability/panel_viz.py\n4 Zero-Dep Cockpit HTML Panels"]
    end

    subgraph DB["SQLite WAL v1.3.0 (~/.lattice-brain/brain.db)"]
        WIT["witnesses (+ code_fingerprint_json)"]
        OBL["obligations (auto-downgraded when stale)"]
        DP["dream_proposals (reviewed -> memory_items)"]
        EVT["run_events (+ witness_stale_code_changed, diff_checked, bundle_exported, bundle_imported)"]
    end

    Triggers --> Core
    CT & STALE --> WIT & OBL
    DIFF --> EVT
    DRM --> DP & EVT
    PORT --> DB
    Core --> PANELS
```

## 3. Schema Migration (`1.2.0 -> 1.3.0`)
- Additive `ALTER TABLE witnesses ADD COLUMN code_fingerprint_json TEXT` on existing DBs (plus present in fresh DDL).
- Idempotent `run_events` `CHECK` upgrade adding `witness_stale_code_changed`, `diff_checked`, `bundle_exported`, `bundle_imported` preserving every existing row and exact `seq`!
- Zero destructive migrations; zero modifications to sibling agent's `snapshot_viz.py` or `tree_viz.py`.

## 4. Verification Plan
- New test suites: `tests/test_epistemic_guards.py` (#1, #2, #3), `tests/test_dream_and_portability.py` (#4, #7, panels), `tests/test_hosts_and_embeddings.py` (#5, #6, diagnostics panel).
- Full regression across all existing 51+ tests + mechanical conformance sweep (`17/17` tables read+written, `30/30` CHECK guards, `0` new silent excepts, `0` Claim-Truth findings, live `braind doctor` + `braind install-skills`).
