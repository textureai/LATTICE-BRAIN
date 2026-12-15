# BOSS-Lite Pipeline Verification — LATTICE-BRAIN

Because `LATTICE-BRAIN` is a 100% standalone desktop product with its own `BossController` (`src/braind/boss/controller.py`), BOSS pipeline verification verifies the complete **LATTICE-BRAIN BOSS-Lite pipeline** end-to-end (no AI-LAB cluster dependency):

```
Goal DAG (topologically sorted over requires/precedes)
  └─▶ TaskEnvelope (Working Set + Hard NML Walls + LFL Dead Ends + Obligation Spec)
        └─▶ WorkerRunner (Provider Family A, e.g. Anthropic / OpenHarness ACP seam)
              ├─▶ Hard NML Wall Pre-Score Check (blocks before scoring → LFL dead end)
              ├─▶ Deterministic Verifier (`claim_truth.verify_python_code` / command runner)
              │     └─▶ Failure triggers obligation-local repair (injects LFL dead end into next TaskEnvelope)
              └─▶ Cross-Family Critic (Provider Family B != Family A; SAME_FAMILY_CRITIC_FORBIDDEN enforced)
                    └─▶ Submits `critic_review` witness → Proof Ladder → 0.80 Publish Gate
                          └─▶ Repeated failures trigger S-Head Crisis Veto → Coherence Anchor (`boss_crisis_veto`)
```

## Live Verification Evidence

1. **Cross-Family Enforcement:** `test_cross_family_critic_enforced` confirms `BossController` refuses same-family `worker` + `critic` with `SAME_FAMILY_CRITIC_FORBIDDEN`.
2. **Repair Loop + LFL Injection + Publish Gate:** `test_boss_pipeline_catches_claim_truth_defect_repairs_and_passes_cross_critic` executes Attempt 1 (broken SQL revocation missing `rowcount`), catches `WRITE_CLAIM_WITHOUT_ROWCOUNT` deterministically, records an LFL dead end, injects that dead end + active Hard NML walls into Attempt 2's `TaskEnvelope`, verifies Attempt 2 via Claim-Truth + cross-family critic, and closes the goal with `outcome == "verified_conclusion"`, `publishable == True`.
3. **S-Head Crisis Veto:** `test_boss_s_head_crisis_veto_on_repeated_hard_nml_violations` proves repeated Hard NML violations (`eval(`) trip `boss_crisis_veto` in `run_events` and terminate honestly as `no_path`.
4. **DAG Topological Order (`GAP-B` caught & repaired):** `test_stress_boss_dag_topological_execution_order` initially FAILED (ran `Deploy binary` before `Build binary`), was fixed via Kahn topological sort over `requires`/`precedes` in `BossController._topological_obligation_order`, and now PASSES (`['Build binary', 'Deploy binary']`).
5. **Transport-Blind HTTP Serialization (`GAP-C` repaired):** `test_openai_and_anthropic_provider_adapters_mock_http` validates exact endpoint URLs, auth headers (`Authorization: Bearer`, `x-api-key`, `anthropic-version`), system prompt splitting, and token usage parsing for both `OpenAICompatProvider` and `AnthropicCompatProvider` via `httpx.MockTransport`.
