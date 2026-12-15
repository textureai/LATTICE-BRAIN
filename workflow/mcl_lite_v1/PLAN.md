# MCL-Lite Implementation Plan (`mcl_lite_v1`)

## 1. Objective
Port AI-LAB's **BOSS-MCL (Meta-Control Layer, Policy Lattice, Guard Envelope, and Read-Only Structured Failure Observations)** cleanly into standalone `LATTICE-BRAIN` (`braind`) with zero AI-LAB cluster/Postgres/dashboard dependencies and 100% backwards-compatible SQLite migration (`1.0.0 -> 1.1.0`) for existing live desktop databases.

## 2. System Architecture Diagram

```mermaid
flowchart LR
    subgraph State["Live SQLite State (brain.db)"]
        GOALS["goals & obligations"]
        BR["branches (PML/LFL)"]
        NML["nml_walls"]
        WIT["witnesses"]
        EVT["run_events (append-only)"]
        TEL["mcl_telemetry (NEW, 1.1.0)"]
    end

    subgraph MCL["MCL-Lite Engine (src/braind/plr/mcl.py)"]
        SNAP["build_state_from_goal()\n-> MetaControlState + symbolic signature"]
        GUARD["apply_guards(state, BossControlEnvelope)\nHard Restriction / Fail-Closed -> [defer]"]
        LAT["PolicyLattice + Utility Scorer\n(min_sample=8, local -> global -> cold_start)"]
        OBS["failure_observations(goal_id, limit)\nRead-Only Grouped Signatures (No Raw Text)"]
    end

    subgraph Callers["Consumers"]
        MCP["MCP Tools (mcl_recommend_action,\nmcl_record_decision, mcl_failure_observations)"]
        BOSS["BossController\n(advisory rank + automatic telemetry recording)"]
    end

    GOALS & BR & NML & WIT & EVT --> SNAP
    SNAP --> GUARD
    GUARD -->|"legal_actions only\n(never widens)"| LAT
    TEL --> LAT
    LAT --> MCP & BOSS
    MCP & BOSS -->|"record_decision()"| TEL
    MCP & BOSS -->|"mcl_decision_recorded"| EVT
    BR & WIT & EVT --> OBS
    OBS --> MCP
```

## 3. AI-LAB → LATTICE-BRAIN Port & Pruning Matrix

| AI-LAB Component | Disposition | Reason |
|---|---|---|
| `plr_meta_controller_state.py` (`MetaControlState`, symbolic bucket signature) | **PORT & SIMPLIFY** | Pure logic; derives metrics directly from local SQLite tables instead of Postgres + Redis/governance RPCs |
| `plr_meta_controller_guards.py` (`BossControlEnvelope`, `apply_guards`, fail-closed `defer`) | **PORT & HARDEN** | Remove silent `except: pass` governance lookups; accept explicit typed guard policy flags + add `s3_coherence_drift` promotion block |
| `plr_meta_controller_learning.py` (9 `MetaControlAction`s, `META_MIN_SAMPLE=8`, deterministic utility) | **PORT** | Keep exact utility formula & `min_sample=8` gate; enforce enum via `constants.py` + SQLite `CHECK` |
| `plr_meta_controller_graph.py` (`PolicyNode`, `PolicyEdge`, `PolicyLattice` telemetry aggregation) | **PORT** | Replace Postgres SQL with pure SQLite aggregation over `mcl_telemetry` |
| `mcl_failure_observations_v1` (grouped failure signatures, max 8 refs, `has_more`, no raw text) | **PORT** | Pure read-only projection over `branches`, `witnesses`, and `run_events` |
| `mcl_dashboard/policy_lattice_adapter.py`, `mcl_flow_policy.html`, `hmr_mcl_panel_ops.py` | **DROP** | AI-LAB dashboard monolith UI — replaced by MCP tools + JSON telemetry |
| `code_foundry_gov_modules/candidates_promotions_and_mcl.py` | **DROP** | Cluster Code Foundry governance daemon — out of scope for desktop sidecar |

## 4. Schema Migration Contract (`1.0.0 -> 1.1.0`)
- Strictly additive `mcl_telemetry` table with programmatically generated `CHECK` constraints (`chosen_action IN MCL_ACTIONS`, `outcome_label IN MCL_OUTCOME_LABELS`).
- Idempotent in-place `run_events` CHECK upgrade inside `BEGIN IMMEDIATE` when upgrading an existing `1.0.0` DB, preserving every existing row and exact `seq` autoincrement value.
- All 30 canonical SQLite enum columns verified by `tests/test_vocabulary_sync.py`.

## 5. Verification Plan
- Unit + integration + migration + BOSS + MCP tests in `tests/test_mcl.py`.
- Full regression across all existing 42 tests (preserving 100% of sibling agent's changes).
- Conformance sweep: `17/17` SQLite tables read+written, `0` silent excepts, `0` Claim-Truth AST findings, live `braind doctor` + `braind status` on `~/.lattice-brain/brain.db`.
