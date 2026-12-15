# Safeguard Adjustments

| Safeguard | Adjustment Applied in Pass 3 | Enforcer |
|---|---|---|
| Witness Freshness Window | Filter verified witnesses by `datetime.fromisoformat(r["created_at"]) >= now_utc - timedelta(seconds=freshness_max_age_seconds)` before counting independence groups and computing confidence | `tests/test_adversarial_stress.py::test_stress_witness_independence_group_and_freshness` |
| BOSS-Lite Obligation DAG Order | Kahn topological ordering over `requires` (`to_id → from_id`) and `precedes` (`from_id → to_id`) before executing obligations | `tests/test_adversarial_stress.py::test_stress_boss_dag_topological_execution_order` |
| Migration & Audit Observability | `braind doctor` verifies `applied_migrations` is non-empty (`ok` requires `bool(migrations)`); `get_portal` and `list_deletion_audit` expose support & deletion rows | Mechanical 16/16 read+write audit + `test_portals.py` + `test_memory_scopes.py` |
| Transport-Blind Provider Verification | Injectable `httpx.BaseTransport` on `OpenAICompatProvider` and `AnthropicCompatProvider` | `tests/test_boss_controller.py::test_openai_and_anthropic_provider_adapters_mock_http` |
